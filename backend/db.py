"""实验设备预约系统 —— 数据库层（双库设计，SQLAlchemy 驱动）。

两个数据库，职责彻底分离：
  - admin 库（本地 admin.db / 云端 Postgres schema `admin`）
        管理员账号(admin_users)、设备目录(equipment)、系统设置(settings)
  - app   库（本地 app.db   / 云端 Postgres schema `app`）
        预约人账号(users)、登录会话(sessions)、真实预约记录(reservations)

设计要点：
  * 本地默认使用两个 SQLite 文件，开箱即用、可持久化到磁盘。
  * 设置 DATABASE_URL（指向托管 PostgreSQL）后，自动切换到云端双 schema，
    数据持久化、不受部署回收影响（解决“每次更新要重新注册 / 只有模板数据”的问题）。
  * 管理员与预约人物理隔离：客户前台永远碰不到管理员账号；管理员审批的是 app 库里
    真实预约人的预约，而不是模板。
"""
import os
import ssl
import secrets
import hashlib
from datetime import datetime, timedelta

from sqlalchemy import (
    create_engine, MetaData, Table, Column, Integer, String, Text, LargeBinary,
    select, insert, update, delete, func, or_, and_, text,
)
from sqlalchemy.engine import Engine

BASE_DIR = os.path.dirname(__file__)
# 桌面版把数据写到用户目录（%APPDATA%\设备预约系统），避免打包目录只读或升级丢失
DATA_DIR = os.environ.get("ERS_DATA_DIR") or BASE_DIR


# ---------------------------------------------------------------------------
# 配置解析：优先环境变量，其次本地 .env（发布到云端时把 PostgreSQL 连接串放这里）
# ---------------------------------------------------------------------------
def _load_dotenv() -> None:
    p = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(p):
        return
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:
        pass


_load_dotenv()

DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()
# 兼容 Render 等平台的 postgres:// 连接串（统一为 pg8000 认识的 postgresql://）
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
USE_PG = DATABASE_URL.startswith("postgresql")

ADMIN_SCHEMA = "admin" if USE_PG else None
APP_SCHEMA = "app" if USE_PG else None

SALT = "ers_salt_v2"
TOKEN_TTL_DAYS = 7


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _make_engine(url: str) -> Engine:
    if not USE_PG:
        return create_engine(
            f"sqlite:///{os.path.join(DATA_DIR, url)}",
            future=True,
            pool_pre_ping=True,
            pool_recycle=180,
            pool_timeout=10,
            pool_size=3,
        )
    # 显式指定 pg8000 驱动（requirements 仅装 pg8000；SQLAlchemy 默认会找 psycopg2）
    if url.startswith("postgresql://"):
        url = "postgresql+pg8000://" + url[len("postgresql://"):]
    # 托管库连接串常带 ?sslmode=require&channel_binding=require 等查询参数，SQLAlchemy 会把
    # 它们原样交给驱动，而 pg8000 不认识这些关键字，连接时会直接抛 TypeError。这里先剥掉
    # 查询串，只留下“需要 TLS”的判断，加密由 ssl_context 负责。
    need_ssl = ("sslmode" in url or "supabase.co" in url
                or "neon.tech" in url or "render.com" in url)
    if "?" in url:
        url = url.split("?", 1)[0]
    # 连接池加固：托管平台（Render 等）会静默回收空闲连接，复用脏连接会让
    # 多语句写事务（DELETE+INSERT）挂起约 30 秒；用定期回收 + socket 超时 +
    # TCP keepalive + 有界池，避免脏连接与无限等待。
    connect_args: dict = {
        "timeout": 15,          # pg8000 socket 读写超时（秒）
        "tcp_keepalive": True,  # TCP keepalive，防止代理空闲断连
    }
    if need_ssl:
        try:
            # 部分托管数据库使用内部 CA / 自签名证书，系统根证书验证会失败；
            # 仍走 TLS 加密传输，仅跳过服务器证书校验（托管库地址固定，可接受）。
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            connect_args["ssl_context"] = ctx
        except Exception:
            pass
    return create_engine(
        url, future=True,
        pool_pre_ping=True,
        pool_recycle=180,   # 连接 180 秒后回收，避免复用被平台回收的脏连接
        pool_timeout=10,    # 池中获取连接的超时（秒）
        pool_size=3,        # 池大小，匹配免费档并发
        connect_args=connect_args,
    )


# 本地：url 作为文件名；云端：两个引擎指向同一 Postgres（靠 schema 区分两张表集合）
if USE_PG:
    admin_engine = _make_engine(DATABASE_URL)
    app_engine = _make_engine(DATABASE_URL)
else:
    admin_engine = _make_engine("admin.db")
    app_engine = _make_engine("app.db")

admin_meta = MetaData(schema=ADMIN_SCHEMA)
app_meta = MetaData(schema=APP_SCHEMA)


# ----------------------------- admin 库表 -----------------------------
admin_users = Table(
    "admin_users", admin_meta,
    Column("id", Integer, primary_key=True),
    Column("username", String(64), unique=True, nullable=False),
    Column("password_hash", String(200), nullable=False),
    Column("display_name", String(64)),
    Column("created_at", String(20)),
)
equipment = Table(
    "equipment", admin_meta,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("category", String(40), server_default="其他"),  # 设备分类（借鉴毕设设备类别管理）
    Column("model", String(120)),
    Column("location", String(120)),
    Column("status", String(20), server_default="available"),
    Column("manager", String(64)),
    Column("description", Text),
    # 设备展示资料（管理员可上传）：设备外观图 / 平台界面截图，二进制直接入库，
    # 免费云实例重启或迁移后图片不丢；技术参数与联系方式供用户端查看
    Column("image_data", LargeBinary),
    Column("image_mime", String(40)),
    Column("screen_data", LargeBinary),
    Column("screen_mime", String(40)),
    Column("specs", Text),
    Column("contact", String(200)),
    # 仪器档案（借鉴湖南大学大型仪器共享平台 sbgx.hnu.edu.cn 的仪器信息表）
    Column("asset_no", String(64)),        # 资产编号
    Column("spec", String(200)),           # 规格
    Column("origin", String(64)),          # 产地
    Column("manufacturer", String(120)),   # 厂家
    Column("belong_unit", String(120)),    # 所属单位/院系
    Column("use_nature", String(40)),      # 使用性质：教学/科研/公共服务
    Column("purchase_date", String(20)),   # 购置日期
    Column("owner_phone", String(40)),     # 负责人电话
    Column("owner_email", String(120)),    # 负责人邮箱
    # 收费标准（校内/校外，自主上机与非自主上机可写在文本里）
    Column("fee_internal", String(120)),
    Column("fee_external", String(120)),
    Column("fee_note", String(200)),
    # 技术资料分区：主要功能及特色 / 样本检测注意事项 / 设备使用相关说明 / 备注
    Column("features", Text),
    Column("note_sample", Text),
    Column("note_usage", Text),
    Column("remark", Text),
    Column("created_at", String(20)),
)
settings = Table(
    "settings", admin_meta,
    Column("key", String(64), primary_key=True),
    Column("value", Text),
    Column("updated_at", String(20)),
)
announcements = Table(
    "announcements", admin_meta,
    Column("id", Integer, primary_key=True),
    Column("title", String(120), nullable=False),
    Column("content", Text),
    Column("active", Integer, server_default="1"),  # 1 展示中 / 0 已停用
    Column("created_at", String(20)),
    Column("updated_at", String(20)),
)


# ----------------------------- app 库表 -----------------------------
users = Table(
    "users", app_meta,
    Column("id", Integer, primary_key=True),
    Column("username", String(64), unique=True, nullable=False),
    Column("password_hash", String(200), nullable=False),
    Column("real_name", String(64)),
    Column("phone", String(32)),
    Column("email", String(120)),
    # 用户类型：internal 校内用户 / external 校外用户（借鉴高校共享平台三角色体系）
    Column("user_type", String(20), server_default="internal"),
    # 账号状态：active 正常 / pending 待审核(校外注册) / disabled 已禁用 / rejected 审核驳回
    Column("status", String(20), server_default="active"),
    Column("org_name", String(120)),    # 校外：单位/公司名称
    Column("org_type", String(40)),     # 校外：单位类型（高校/科研院所/企业/其他）
    Column("department", String(80)),   # 校内：院系/部门
    Column("student_id", String(40)),   # 校内：学号/工号
    Column("supervisor", String(64)),   # 导师/课题组负责人
    # 邮箱验证（账号安全）：邮箱是否已验证（验证码存 verify_codes 表）
    Column("email_verified", Integer, server_default="0"),
    # 账号安全（密保提问 + 注册 IP 频控）：密保问题、答案哈希、注册来源 IP
    Column("security_question", String(200)),
    Column("security_answer_hash", String(200)),
    Column("register_ip", String(64)),
    # 个人信息保护：同意记录（时间 + 告知版本），用于证明注册时已取得同意
    Column("privacy_consent_at", String(30)),
    Column("privacy_consent_version", String(20)),
    # 登录安全（借鉴毕设登录日志与防爆破）：连续失败次数 + 锁定截止时间
    Column("failed_attempts", Integer, server_default="0"),
    Column("locked_until", String(20)),
    Column("created_at", String(20)),
)
repairs = Table(
    "repairs", app_meta,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False),   # 报修人
    Column("equipment_id", Integer, nullable=False),
    Column("equipment_name", String(120)),        # 设备名快照（设备可能被改/删）
    Column("issue", Text, nullable=False),        # 故障描述
    Column("status", String(20), server_default="pending"),
    # pending 待处理 / handling 处理中 / fixed 已修复 / closed 已关闭
    Column("handler", String(64)),                # 处理人（管理员）
    Column("handle_note", Text),                  # 处理说明
    Column("pre_status", String(20)),             # 报修前的设备状态（修复后按此回滚）
    Column("created_at", String(20)),
    Column("handled_at", String(20)),
)
favorites = Table(
    "favorites", app_meta,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False),
    Column("equipment_id", Integer, nullable=False),
    Column("created_at", String(20)),
)
verify_codes = Table(
    "verify_codes", app_meta,
    Column("id", Integer, primary_key=True),
    Column("email", String(120), nullable=False, index=True),
    Column("purpose", String(20), nullable=False),  # register 注册 / reset 找回密码
    Column("code_hash", String(200), nullable=False),
    Column("expires_at", String(20), nullable=False),
    Column("created_at", String(20)),
)
sessions = Table(
    "sessions", app_meta,
    Column("token", String(80), primary_key=True),
    Column("user_id", Integer, nullable=False),
    Column("role", String(20), nullable=False),  # 'admin' | 'user'
    Column("created_at", String(20)),
    Column("expires_at", String(20)),
)
reservations = Table(
    "reservations", app_meta,
    Column("id", Integer, primary_key=True),
    Column("code", String(32)),                  # 预约编号（ER+日期+4位，便于口头核对）
    Column("user_id", Integer, nullable=False),
    Column("equipment_id", Integer, nullable=False),
    Column("equipment_name", String(120)),       # 设备名快照，避免跨库 join
    Column("start_time", String(20), nullable=False),
    Column("end_time", String(20), nullable=False),
    Column("purpose", Text),
    Column("status", String(20), server_default="pending"),
    Column("approver_id", Integer),
    Column("approve_note", Text),
    Column("approved_at", String(20)),
    Column("pre_status", String(20)),            # 取消申请前的状态（管理员驳回取消时回滚）
    Column("checkin_at", String(20)),
    Column("checkout_at", String(20)),
    Column("created_at", String(20)),
)


# ----------------------------- 密码 / 令牌 -----------------------------
def hash_pwd(p: str) -> str:
    return f"{SALT}:{hashlib.sha256((SALT + p).encode()).hexdigest()}"


def verify_pwd(p: str, stored: str) -> bool:
    return hash_pwd(p) == (stored or "")


def new_token() -> str:
    return secrets.token_hex(32)


# ----------------------------- 会话（app 库） -----------------------------
def create_session(token: str, user_id: int, role: str) -> None:
    expires = (datetime.now() + timedelta(days=TOKEN_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    with app_engine.begin() as c:
        c.execute(insert(sessions).values(
            token=token, user_id=user_id, role=role,
            created_at=now_str(), expires_at=expires,
        ))


def get_session(token: str):
    with app_engine.connect() as c:
        r = c.execute(select(sessions).where(sessions.c.token == token)).mappings().first()
    return dict(r) if r else None


def delete_session(token: str) -> None:
    with app_engine.begin() as c:
        c.execute(delete(sessions).where(sessions.c.token == token))


# ----------------------------- 管理员（admin 库） -----------------------------
def get_admin(username: str):
    with admin_engine.connect() as c:
        r = c.execute(select(admin_users).where(admin_users.c.username == username)).mappings().first()
    return dict(r) if r else None


def get_admin_by_id(uid: int):
    with admin_engine.connect() as c:
        r = c.execute(select(admin_users).where(admin_users.c.id == uid)).mappings().first()
    return dict(r) if r else None


# ----------------------------- 预约人（app 库） -----------------------------
def username_exists(username: str) -> bool:
    with app_engine.connect() as c:
        r = c.execute(select(users.c.id).where(users.c.username == username)).first()
    return r is not None


def create_user(
    username: str, password: str, real_name: str = "", phone: str = "",
    user_type: str = "internal", status: str = "active", email: str = "",
    org_name: str = "", org_type: str = "", department: str = "",
    student_id: str = "", supervisor: str = "",
    security_question: str = "", security_answer_hash: str = "", register_ip: str = "",
    privacy_consent_at: str = "", privacy_consent_version: str = "",
) -> int:
    with app_engine.begin() as c:
        res = c.execute(insert(users).values(
            username=username, password_hash=hash_pwd(password),
            real_name=real_name, phone=phone, email=email,
            user_type=user_type, status=status,
            org_name=org_name, org_type=org_type,
            department=department, student_id=student_id, supervisor=supervisor,
            security_question=security_question, security_answer_hash=security_answer_hash,
            register_ip=register_ip,
            privacy_consent_at=privacy_consent_at,
            privacy_consent_version=privacy_consent_version,
            created_at=now_str(),
        ))
        return res.inserted_primary_key[0]


def count_users_by_ip(ip: str) -> int:
    """同一 IP 已注册账号数（注册频控用）。"""
    if not ip:
        return 0
    with app_engine.connect() as c:
        return c.execute(
            select(func.count()).select_from(users).where(users.c.register_ip == ip)
        ).scalar() or 0


def get_user(username: str):
    with app_engine.connect() as c:
        r = c.execute(select(users).where(users.c.username == username)).mappings().first()
    return dict(r) if r else None


def get_user_by_id(uid: int):
    with app_engine.connect() as c:
        r = c.execute(select(users).where(users.c.id == uid)).mappings().first()
    return dict(r) if r else None


def count_users() -> int:
    with app_engine.connect() as c:
        return c.execute(select(func.count()).select_from(users)).scalar() or 0


# ----------------------------- 用户管理（管理员，借鉴佰能"用户管理"） -----------------------------
def list_users(user_type: str = "", status: str = "", kw: str = "") -> list:
    """管理员视角用户列表：可按类型/状态/关键词(用户名/姓名/单位/院系)筛选。"""
    stmt = select(users)
    if user_type:
        stmt = stmt.where(users.c.user_type == user_type)
    if status:
        stmt = stmt.where(users.c.status == status)
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(
            users.c.username.like(like), users.c.real_name.like(like),
            users.c.org_name.like(like), users.c.department.like(like),
            users.c.student_id.like(like),
        ))
    stmt = stmt.order_by(users.c.id.desc())
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def set_user_status(uid: int, status: str) -> int:
    """启用/禁用/驳回用户账号。"""
    with app_engine.begin() as c:
        return c.execute(update(users).where(users.c.id == uid).values(status=status)).rowcount


def cancel_user_account(uid: int) -> int:
    """注销账号：保留历史记录用于审计，状态标记为 cancelled，并清理登录会话。"""
    with app_engine.begin() as c:
        n = c.execute(update(users).where(users.c.id == uid).values(
            status="cancelled", failed_attempts=0, locked_until=None,
        )).rowcount
        c.execute(delete(sessions).where(and_(
            sessions.c.user_id == uid, sessions.c.role == "user",
        )))
        return n


def set_user_type(uid: int, user_type: str) -> int:
    with app_engine.begin() as c:
        return c.execute(update(users).where(users.c.id == uid).values(user_type=user_type)).rowcount


def reset_user_password(uid: int, password: str) -> int:
    """重置密码（管理员/忘记密码），同时清除登录失败锁定，实现账号解锁。"""
    with app_engine.begin() as c:
        return c.execute(
            update(users).where(users.c.id == uid).values(
                password_hash=hash_pwd(password), failed_attempts=0, locked_until=None,
            )
        ).rowcount


def count_pending_users() -> int:
    with app_engine.connect() as c:
        return c.execute(
            select(func.count()).select_from(users).where(users.c.status == "pending")
        ).scalar() or 0


# ----------------------------- 设备收藏（借鉴佰能"设备收藏"红心） -----------------------------
def list_favorites(user_id: int) -> list:
    """当前用户收藏的设备 id 集合。"""
    stmt = select(favorites.c.equipment_id).where(favorites.c.user_id == user_id)
    with app_engine.connect() as c:
        return [r[0] for r in c.execute(stmt).all()]


def is_favorite(user_id: int, eid: int) -> bool:
    with app_engine.connect() as c:
        r = c.execute(select(favorites.c.id).where(and_(
            favorites.c.user_id == user_id, favorites.c.equipment_id == eid,
        )).limit(1)).first()
    return r is not None


def add_favorite(user_id: int, eid: int) -> None:
    with app_engine.begin() as c:
        c.execute(insert(favorites).values(user_id=user_id, equipment_id=eid, created_at=now_str()))


def remove_favorite(user_id: int, eid: int) -> None:
    with app_engine.begin() as c:
        c.execute(delete(favorites).where(and_(
            favorites.c.user_id == user_id, favorites.c.equipment_id == eid,
        )))


# ----------------------------- 邮箱验证码（账号安全） -----------------------------
def get_user_by_email(email: str):
    if not email:
        return None
    with app_engine.connect() as c:
        r = c.execute(select(users).where(users.c.email == email)).mappings().first()
    return dict(r) if r else None


def set_verify_code(email: str, purpose: str, code_hash: str, expires_at: str) -> None:
    """写入（或覆盖）邮箱验证码，仅保留最新一条。"""
    with app_engine.begin() as c:
        c.execute(delete(verify_codes).where(and_(
            verify_codes.c.email == email, verify_codes.c.purpose == purpose,
        )))
        c.execute(insert(verify_codes).values(
            email=email, purpose=purpose, code_hash=code_hash,
            expires_at=expires_at, created_at=now_str(),
        ))


def seconds_since_last_code(email: str, purpose: str) -> int:
    """距上一次给该邮箱发同类验证码的秒数（无记录返回一个大数），用于 60s 冷却。"""
    with app_engine.connect() as c:
        last = c.execute(
            select(verify_codes.c.created_at).where(and_(
                verify_codes.c.email == email, verify_codes.c.purpose == purpose,
            )).order_by(verify_codes.c.id.desc()).limit(1)
        ).scalar()
    if not last:
        return 10 ** 9
    try:
        return int((datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds())
    except Exception:
        return 10 ** 9


def check_verify_code(email: str, purpose: str, code: str) -> bool:
    """校验验证码：哈希一致且未过期。校验通过后删除该条记录（一次性）。"""
    now = now_str()
    with app_engine.begin() as c:
        r = c.execute(
            select(verify_codes).where(and_(
                verify_codes.c.email == email, verify_codes.c.purpose == purpose,
            )).order_by(verify_codes.c.id.desc()).limit(1)
        ).mappings().first()
        if not r:
            return False
        if r["expires_at"] < now:
            return False
        if r["code_hash"] != code:  # code 传入前由调用方哈希
            return False
        c.execute(delete(verify_codes).where(verify_codes.c.id == r["id"]))
        return True


def set_email_verified(uid: int) -> None:
    with app_engine.begin() as c:
        c.execute(update(users).where(users.c.id == uid).values(email_verified=1))


def set_user_email(uid: int, email: str) -> None:
    with app_engine.begin() as c:
        c.execute(update(users).where(users.c.id == uid).values(email=email))


# ----------------------------- 登录安全（防爆破锁定） -----------------------------
MAX_LOGIN_ATTEMPTS = 5
LOCK_MINUTES = 15


def record_login_fail(uid: int) -> bool:
    """登录失败：计数 +1；达到阈值返回 True（触发锁定）。"""
    with app_engine.begin() as c:
        r = c.execute(select(users.c.failed_attempts).where(users.c.id == uid)).scalar() or 0
        n = r + 1
        if n >= MAX_LOGIN_ATTEMPTS:
            locked = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
            c.execute(update(users).where(users.c.id == uid).values(failed_attempts=0, locked_until=locked))
            return True
        c.execute(update(users).where(users.c.id == uid).values(failed_attempts=n))
        return False


def reset_login_fails(uid: int) -> None:
    with app_engine.begin() as c:
        c.execute(update(users).where(users.c.id == uid).values(failed_attempts=0, locked_until=None))


def user_locked(u: dict) -> bool:
    return bool(u.get("locked_until")) and u["locked_until"] > now_str()


# ----------------------------- 通知公告（admin 库） -----------------------------
def list_announcements(active_only: bool = False) -> list:
    stmt = select(announcements)
    if active_only:
        stmt = stmt.where(announcements.c.active == 1)
    stmt = stmt.order_by(announcements.c.id.desc()).limit(10)
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def get_announcement(aid: int):
    with admin_engine.connect() as c:
        r = c.execute(select(announcements).where(announcements.c.id == aid)).mappings().first()
    return dict(r) if r else None


def create_announcement(title: str, content: str) -> int:
    with admin_engine.begin() as c:
        r = c.execute(insert(announcements).values(
            title=title, content=content, active=1,
            created_at=now_str(), updated_at=now_str(),
        ))
        return r.inserted_primary_key[0]


def set_announcement_active(aid: int, active: int) -> None:
    with admin_engine.begin() as c:
        c.execute(update(announcements).where(announcements.c.id == aid).values(active=active, updated_at=now_str()))


def delete_announcement(aid: int) -> None:
    with admin_engine.begin() as c:
        c.execute(delete(announcements).where(announcements.c.id == aid))


# ----------------------------- 设备报修（app 库，借鉴毕设设备报障流程） -----------------------------
def create_repair(user_id: int, equipment_id: int, equipment_name: str, issue: str,
                  pre_status: str = "") -> int:
    with app_engine.begin() as c:
        r = c.execute(insert(repairs).values(
            user_id=user_id, equipment_id=equipment_id,
            equipment_name=equipment_name, issue=issue, pre_status=pre_status,
            status="pending", created_at=now_str(),
        ))
        return r.inserted_primary_key[0]


def get_repair(rid: int):
    with app_engine.connect() as c:
        r = c.execute(select(repairs).where(repairs.c.id == rid)).mappings().first()
    return dict(r) if r else None


def list_repairs(status: str = "") -> list:
    stmt = select(repairs)
    if status:
        stmt = stmt.where(repairs.c.status == status)
    stmt = stmt.order_by(repairs.c.id.desc())
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def list_my_repairs(user_id: int) -> list:
    stmt = select(repairs).where(repairs.c.user_id == user_id).order_by(repairs.c.id.desc())
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def set_repair_status(rid: int, status: str, handler: str = "", note: str = "") -> None:
    vals = {"status": status, "handled_at": now_str()}
    if handler:
        vals["handler"] = handler
    if note:
        vals["handle_note"] = note
    with app_engine.begin() as c:
        c.execute(update(repairs).where(repairs.c.id == rid).values(**vals))


def count_pending_repairs() -> int:
    with app_engine.connect() as c:
        return c.execute(select(func.count()).select_from(repairs).where(repairs.c.status == "pending")).scalar() or 0


# ----------------------------- 设备目录（admin 库） -----------------------------
# 对外字段：不返回图片二进制本身（避免列表接口臃肿），只给是否已上传的标记，
# 图片由 /api/equipment/{id}/image 单独提供
_EQUIP_PUBLIC_COLS = [
    equipment.c.id, equipment.c.name, equipment.c.category, equipment.c.model,
    equipment.c.location, equipment.c.status, equipment.c.manager,
    equipment.c.description, equipment.c.specs, equipment.c.contact,
    equipment.c.asset_no, equipment.c.spec, equipment.c.origin,
    equipment.c.manufacturer, equipment.c.belong_unit, equipment.c.use_nature,
    equipment.c.purchase_date, equipment.c.owner_phone, equipment.c.owner_email,
    equipment.c.fee_internal, equipment.c.fee_external, equipment.c.fee_note,
    equipment.c.features, equipment.c.note_sample, equipment.c.note_usage,
    equipment.c.remark,
    equipment.c.created_at,
    equipment.c.image_data.isnot(None).label("has_image"),
    equipment.c.screen_data.isnot(None).label("has_screen"),
]


def list_equipment(kw: str = "", status: str = "", category: str = "", unit: str = "") -> list:
    stmt = select(*_EQUIP_PUBLIC_COLS)
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(
            equipment.c.name.like(like), equipment.c.model.like(like),
            equipment.c.location.like(like), equipment.c.manager.like(like),
            equipment.c.category.like(like), equipment.c.manufacturer.like(like),
            equipment.c.asset_no.like(like), equipment.c.description.like(like),
            equipment.c.specs.like(like), equipment.c.features.like(like),
        ))
    if status:
        stmt = stmt.where(equipment.c.status == status)
    if category:
        stmt = stmt.where(equipment.c.category == category)
    if unit:
        stmt = stmt.where(equipment.c.belong_unit == unit)
    stmt = stmt.order_by(equipment.c.id.desc())
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def equipment_categories() -> list:
    """所有设备分类（去重），用于筛选下拉。"""
    with admin_engine.connect() as c:
        rows = c.execute(select(equipment.c.category).distinct().order_by(equipment.c.category)).scalars().all()
    return [r for r in rows if r] or ["其他"]


def get_equipment(eid: int):
    with admin_engine.connect() as c:
        r = c.execute(select(*_EQUIP_PUBLIC_COLS).where(equipment.c.id == eid)).mappings().first()
    return dict(r) if r else None


def get_equipment_image(eid: int, kind: str = "device"):
    """取设备图片二进制：kind=device 外观图 / screen 平台界面截图。"""
    col = equipment.c.screen_data if kind == "screen" else equipment.c.image_data
    mime_col = equipment.c.screen_mime if kind == "screen" else equipment.c.image_mime
    with admin_engine.connect() as c:
        r = c.execute(select(col, mime_col).where(equipment.c.id == eid)).first()
    if not r or not r[0]:
        return None, None
    return bytes(r[0]), (r[1] or "image/png")


def equipment_schedule(eid: int, days: int = 7, start: str = "", end: str = "") -> list:
    """设备占用时段（pending/approved/in_use/cancel_requested），用于预约冲突可视化与排期表。

    借鉴 NEMO 日历预约：预约前先看设备排期，避免提交后才冲突。
    start/end 为 'YYYY-MM-DD HH:MM'，传入时按区间过滤，否则取未来 N 天。
    返回含预约人身份字段，由接口层按角色决定是否脱敏。
    """
    conds = [
        reservations.c.equipment_id == eid,
        reservations.c.status.in_(["pending", "approved", "in_use", "cancel_requested"]),
    ]
    now = datetime.now()
    if start:
        conds.append(reservations.c.end_time >= _norm_dt(start))
    else:
        conds.append(reservations.c.end_time >= now.strftime("%Y-%m-%d %H:%M"))
    if end:
        conds.append(reservations.c.start_time <= _norm_dt(end))
    else:
        conds.append(reservations.c.start_time <= (now + timedelta(days=days)).strftime("%Y-%m-%d %H:%M"))
    stmt = (
        select(
            reservations.c.id, reservations.c.code, reservations.c.start_time, reservations.c.end_time,
            reservations.c.status, reservations.c.purpose, reservations.c.user_id,
            users.c.real_name.label("user_name"), users.c.user_type.label("user_type"),
            users.c.username.label("username"), users.c.student_id, users.c.department,
            users.c.phone, users.c.email,
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .where(and_(*conds))
        .order_by(reservations.c.start_time.asc())
    )
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def _norm_dt(v: str) -> str:
    """把 2026-12-05T09:00 / 2026-12-05 09:00 统一成 'YYYY-MM-DD HH:MM'。"""
    return (v or "").replace("T", " ")[:16]


def equipment_usage_history(eid: int, limit: int = 10) -> list:
    """设备已使用记录（含使用中/已完成），用于设备详情页。"""
    stmt = (
        select(
            reservations.c.id, reservations.c.start_time, reservations.c.end_time,
            reservations.c.status, reservations.c.purpose, reservations.c.checkin_at,
            reservations.c.checkout_at,
            users.c.real_name.label("user_name"), users.c.user_type.label("user_type"),
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .where(and_(
            reservations.c.equipment_id == eid,
            reservations.c.status.in_(["in_use", "used", "rejected", "cancelled"]),
        ))
        .order_by(reservations.c.start_time.desc()).limit(limit)
    )
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def report_data(start: str = "", end: str = "", equipment_id: int = 0,
                user_type: str = "", supervisor: str = "") -> dict:
    """预约统计：按设备、校内/校外、人员、导师、日期汇总计划与实际执行。

    计划：未取消、未驳回的预约；执行：已签到或状态为使用中/已完成。
    时长单位小时，执行时长优先按签到/签退计算，缺少签退时按预约时段估算。
    """
    from collections import defaultdict

    conds = []
    if start:
        conds.append(reservations.c.start_time >= (start.replace("T", " ")[:10] + " 00:00"))
    if end:
        conds.append(reservations.c.start_time <= (end.replace("T", " ")[:10] + " 23:59"))
    if equipment_id:
        conds.append(reservations.c.equipment_id == int(equipment_id))
    if user_type:
        conds.append(users.c.user_type == user_type)
    if supervisor:
        conds.append(users.c.supervisor.like("%" + supervisor.strip() + "%"))
    stmt = (
        select(
            reservations.c.id, reservations.c.start_time, reservations.c.end_time,
            reservations.c.status, reservations.c.equipment_id, reservations.c.equipment_name,
            reservations.c.user_id, reservations.c.checkin_at, reservations.c.checkout_at,
            reservations.c.created_at,
            users.c.real_name.label("user_name"), users.c.username,
            users.c.user_type, users.c.department, users.c.supervisor,
            users.c.student_id,
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .where(and_(*conds))
        .order_by(reservations.c.start_time.asc())
    )
    with app_engine.connect() as c:
        rows = [dict(r) for r in c.execute(stmt).mappings().all()]

    def _minutes(a: str, b: str) -> int:
        try:
            x = datetime.strptime(str(a)[:16].replace("T", " "), "%Y-%m-%d %H:%M")
            y = datetime.strptime(str(b)[:16].replace("T", " "), "%Y-%m-%d %H:%M")
            return max(0, int((y - x).total_seconds() // 60))
        except Exception:
            return 0

    def _planned(row) -> bool:
        return row["status"] not in ("cancelled", "rejected")

    def _executed(row) -> bool:
        return bool(row.get("checkin_at")) or row["status"] in ("in_use", "used")

    def _exec_minutes(row) -> int:
        if not _executed(row):
            return 0
        if row.get("checkin_at"):
            return _minutes(row["checkin_at"], row.get("checkout_at") or now_str())
        return _minutes(row["start_time"], row["end_time"])

    def _new(label, key="", extra=None):
        d = {"key": key, "label": label, "planned": 0, "executed": 0,
             "completed": 0, "planned_hours": 0.0, "executed_hours": 0.0,
             "people": 0, "_uids": set()}
        if extra:
            d.update(extra)
        return d

    def _add(d, row):
        if _planned(row):
            d["planned"] += 1
            d["planned_hours"] += _minutes(row["start_time"], row["end_time"]) / 60.0
        if _executed(row):
            d["executed"] += 1
            d["executed_hours"] += _exec_minutes(row) / 60.0
        if row["status"] == "used":
            d["completed"] += 1
        d["_uids"].add(row["user_id"])

    summary = _new("全部")
    by_equip = {}
    by_type = {}
    by_user = {}
    by_super = {}
    by_date = {}
    for row in rows:
        _add(summary, row)
        eid = str(row["equipment_id"])
        if eid not in by_equip:
            by_equip[eid] = _new(row.get("equipment_name") or ("设备 #" + eid), eid)
        _add(by_equip[eid], row)

        typ = row.get("user_type") or "unknown"
        if typ not in by_type:
            by_type[typ] = _new(typ, typ)
        _add(by_type[typ], row)

        uid = str(row["user_id"])
        if uid not in by_user:
            by_user[uid] = _new(row.get("user_name") or row.get("username") or ("用户 #" + uid), uid,
                                {"username": row.get("username") or "", "user_type": row.get("user_type") or ""})
        _add(by_user[uid], row)

        sup = (row.get("supervisor") or "").strip() or "__none__"
        if sup not in by_super:
            by_super[sup] = _new("未填写" if sup == "__none__" else sup, sup)
        _add(by_super[sup], row)

        day = (row["start_time"] or "")[:10]
        if day not in by_date:
            by_date[day] = _new(day, day)
        _add(by_date[day], row)

    def _dump(d):
        planned = d["planned"]
        return {
            "key": d["key"], "label": d["label"], "planned": planned,
            "executed": d["executed"], "completed": d["completed"],
            "rate": round((d["executed"] / planned * 100.0), 1) if planned else 0.0,
            "planned_hours": round(d["planned_hours"], 1),
            "executed_hours": round(d["executed_hours"], 1),
            "people": len(d["_uids"]),
            "username": d.get("username", ""),
            "user_type": d.get("user_type", ""),
        }

    summary["planned_hours"] = round(summary["planned_hours"], 1)
    summary["executed_hours"] = round(summary["executed_hours"], 1)
    return {
        "summary": _dump(summary),
        "by_equipment": sorted([_dump(v) for v in by_equip.values()], key=lambda x: (-x["planned"], x["label"])),
        "by_user_type": sorted([_dump(v) for v in by_type.values()], key=lambda x: x["key"]),
        "by_user": sorted([_dump(v) for v in by_user.values()], key=lambda x: (-x["planned"], x["label"])),
        "by_supervisor": sorted([_dump(v) for v in by_super.values()], key=lambda x: (-x["planned"], x["label"])),
        "by_date": sorted([_dump(v) for v in by_date.values()], key=lambda x: x["key"]),
        "total_rows": len(rows),
    }

def equipment_stats(eid: int) -> dict:
    """设备使用统计（借鉴湖大平台详情页的「使用者 / 机时次数 / 总时长 / 收藏者」）。"""
    done = ["approved", "in_use", "used"]
    with app_engine.connect() as c:
        agg = c.execute(
            select(
                func.count(func.distinct(reservations.c.user_id)).label("users"),
                func.count().label("books"),
            ).where(and_(
                reservations.c.equipment_id == eid,
                reservations.c.status.in_(done),
            ))
        ).mappings().first()
        rows = c.execute(
            select(reservations.c.start_time, reservations.c.end_time)
            .where(and_(
                reservations.c.equipment_id == eid,
                reservations.c.status.in_(done),
            ))
        ).all()
        fav = c.execute(
            select(func.count()).select_from(favorites)
            .where(favorites.c.equipment_id == eid)
        ).scalar() or 0
    minutes = 0
    for start, end in rows:
        try:
            s = datetime.strptime(str(start)[:16], "%Y-%m-%d %H:%M")
            e = datetime.strptime(str(end)[:16], "%Y-%m-%d %H:%M")
            minutes += max(0, int((e - s).total_seconds() // 60))
        except Exception:
            continue
    return {
        "users": int(agg["users"] or 0) if agg else 0,
        "books": int(agg["books"] or 0) if agg else 0,
        "hours": round(minutes / 60.0, 1),
        "favs": int(fav),
    }


def similar_equipment(eid: int, category: str = "", limit: int = 5) -> list:
    """同类仪器：同分类的其他设备（用于详情页「同类仪器」标签）。"""
    stmt = select(*_EQUIP_PUBLIC_COLS).where(equipment.c.id != eid)
    if category:
        stmt = stmt.where(equipment.c.category == category)
    stmt = stmt.order_by(equipment.c.id.desc()).limit(limit)
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def create_equipment(**fields) -> int:
    fields.setdefault("created_at", now_str())
    with admin_engine.begin() as c:
        res = c.execute(insert(equipment).values(**fields))
        return res.inserted_primary_key[0]


def update_equipment(eid: int, **fields) -> int:
    with admin_engine.begin() as c:
        res = c.execute(update(equipment).where(equipment.c.id == eid).values(**fields))
        return res.rowcount


def delete_equipment_row(eid: int) -> None:
    with admin_engine.begin() as c:
        c.execute(delete(equipment).where(equipment.c.id == eid))


def count_equipment() -> int:
    with admin_engine.connect() as c:
        return c.execute(select(func.count()).select_from(equipment)).scalar() or 0


# ----------------------------- 预约（app 库） -----------------------------
def has_active_reservations(eid: int) -> bool:
    with app_engine.connect() as c:
        r = c.execute(select(reservations.c.id).where(and_(
            reservations.c.equipment_id == eid,
            reservations.c.status.in_(["pending", "approved", "in_use"]),
        )).limit(1)).first()
    return r is not None


class ReservationConflict(Exception):
    """创建预约时发现的时段冲突（事务内二次校验，防并发双写）。"""

    def __init__(self, kind: str, row: dict):
        self.kind = kind  # 'equipment' 设备被占 / 'user' 本人同时段已有预约
        self.row = row
        super().__init__(kind)


def gen_reservation_code() -> str:
    """预约编号：ER + 年月日 + 4 位随机十六进制，如 ER20261204-A1B2。"""
    return "ER%s-%s" % (datetime.now().strftime("%Y%m%d"), secrets.token_hex(2).upper())


def _equipment_conflict(c, eid: int, start: str, end: str):
    stmt = (
        select(reservations.c.id, users.c.real_name, reservations.c.start_time, reservations.c.end_time)
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .where(and_(
            reservations.c.equipment_id == eid,
            reservations.c.status.in_(["pending", "approved", "in_use"]),
            reservations.c.end_time > start,
            reservations.c.start_time < end,
        ))
    )
    r = c.execute(stmt).mappings().first()
    return dict(r) if r else None


def _user_conflict(c, user_id: int, start: str, end: str):
    stmt = (
        select(reservations.c.id, reservations.c.equipment_name,
               reservations.c.start_time, reservations.c.end_time)
        .where(and_(
            reservations.c.user_id == user_id,
            reservations.c.status.in_(["pending", "approved", "in_use"]),
            reservations.c.end_time > start,
            reservations.c.start_time < end,
        ))
        .order_by(reservations.c.start_time)
        .limit(1)
    )
    r = c.execute(stmt).mappings().first()
    return dict(r) if r else None


def create_reservation(user_id: int, eid: int, ename: str, start: str, end: str, purpose: str):
    """创建预约（返回 id, code）。事务内做锁+二次冲突校验，避免两人同抢或一人同时段多约。"""
    code = gen_reservation_code()
    with app_engine.begin() as c:
        if USE_PG:
            # 同一设备的创建串行化；SQLite 由写事务本身串行
            c.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": int(eid)})
        eqc = _equipment_conflict(c, eid, start, end)
        if eqc:
            raise ReservationConflict("equipment", eqc)
        uc = _user_conflict(c, user_id, start, end)
        if uc:
            raise ReservationConflict("user", uc)
        res = c.execute(insert(reservations).values(
            user_id=user_id, equipment_id=eid, equipment_name=ename,
            start_time=start, end_time=end, purpose=purpose,
            status="pending", code=code, created_at=now_str(),
        ))
        return res.inserted_primary_key[0], code


def check_conflict(eid: int, start: str, end: str):
    with app_engine.connect() as c:
        return _equipment_conflict(c, eid, start, end)


def check_user_conflict(user_id: int, start: str, end: str):
    """同一预约人在同一时段是否已有其他预约（含待审核/已通过/使用中）。"""
    with app_engine.connect() as c:
        return _user_conflict(c, user_id, start, end)



def list_my(user_id: int, status: str = "", kw: str = "") -> list:
    stmt = select(reservations).where(reservations.c.user_id == user_id)
    if status:
        stmt = stmt.where(reservations.c.status == status)
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(
            reservations.c.equipment_name.like(like), reservations.c.purpose.like(like)))
    stmt = stmt.order_by(reservations.c.start_time.desc(), reservations.c.id.desc())
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def list_all(status: str = "", eid: int = 0, kw: str = "") -> list:
    stmt = (
        select(
            reservations, users.c.real_name.label("user_name"),
            users.c.username.label("user_username"),
            users.c.user_type.label("user_type"), users.c.status.label("user_status"),
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
    )
    if status:
        stmt = stmt.where(reservations.c.status == status)
    if eid:
        stmt = stmt.where(reservations.c.equipment_id == eid)
    if kw:
        like = f"%{kw}%"
        stmt = stmt.where(or_(
            users.c.real_name.like(like), users.c.username.like(like),
            reservations.c.equipment_name.like(like), reservations.c.purpose.like(like)))
    stmt = stmt.order_by(reservations.c.created_at.desc(), reservations.c.id.desc())
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def get_reservation(rid: int):
    with app_engine.connect() as c:
        r = c.execute(select(reservations).where(reservations.c.id == rid)).mappings().first()
    return dict(r) if r else None


def set_reservation_status(rid: int, status: str, expected=None, expected_any=None, **fields) -> bool:
    """带期望状态的条件更新：并发下只有状态仍匹配的那一次请求生效。

    返回 True 表示本次更新真正写入了；False 表示状态已被他人改动。
    """
    fields["status"] = status
    stmt = update(reservations).where(reservations.c.id == rid)
    if expected:
        stmt = stmt.where(reservations.c.status == expected)
    elif expected_any:
        stmt = stmt.where(reservations.c.status.in_(list(expected_any)))
    with app_engine.begin() as c:
        res = c.execute(stmt.values(**fields))
        return res.rowcount > 0


def count_reservations() -> int:
    with app_engine.connect() as c:
        return c.execute(select(func.count()).select_from(reservations)).scalar() or 0


def res_by_status() -> dict:
    with app_engine.connect() as c:
        rows = c.execute(
            select(reservations.c.status, func.count().label("c")).group_by(reservations.c.status)
        ).mappings().all()
    return {r["status"]: r["c"] for r in rows}


def equip_by_status() -> dict:
    with admin_engine.connect() as c:
        rows = c.execute(
            select(equipment.c.status, func.count().label("c")).group_by(equipment.c.status)
        ).mappings().all()
    return {r["status"]: r["c"] for r in rows}


def top_equipment() -> list:
    stmt = (
        select(reservations.c.equipment_name, func.count().label("c"))
        .group_by(reservations.c.equipment_id, reservations.c.equipment_name)
        .order_by(func.count().desc()).limit(5)
    )
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def home_snapshot() -> dict:
    """预约人首页聚合数据：平台统计、分类/平台矩阵、实时动态与近 7 天排行。"""
    now = datetime.now()
    cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    now_s = now.strftime("%Y-%m-%d %H:%M:%S")

    with admin_engine.connect() as c:
        eq_rows = c.execute(
            select(equipment.c.id, equipment.c.name, equipment.c.category,
                   equipment.c.belong_unit, equipment.c.status)
        ).mappings().all()
    eq_map = {r["id"]: dict(r) for r in eq_rows}

    # 仪器分类 / 所属平台矩阵（按数量降序）
    cat_counts, unit_counts = {}, {}
    for r in eq_rows:
        cat = (r["category"] or "其他").strip() or "其他"
        unit = (r["belong_unit"] or "").strip()
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        if unit:
            unit_counts[unit] = unit_counts.get(unit, 0) + 1
    categories = [{"name": k, "count": v} for k, v in
                  sorted(cat_counts.items(), key=lambda x: (-x[1], x[0]))]
    units = [{"name": k, "count": v} for k, v in
             sorted(unit_counts.items(), key=lambda x: (-x[1], x[0]))]

    with app_engine.connect() as c:
        total_users = c.execute(select(func.count()).select_from(users)).scalar() or 0
        total_res = c.execute(select(func.count()).select_from(reservations)).scalar() or 0
        week_res = c.execute(
            select(func.count()).select_from(reservations)
            .where(reservations.c.created_at >= cutoff)
            .where(reservations.c.status.notin_(["cancelled", "rejected"]))
        ).scalar() or 0

        # 实时预约动态：只取未来已通过的预约，姓名在 API 层脱敏
        live_rows = c.execute(
            select(
                reservations.c.equipment_id, reservations.c.equipment_name,
                reservations.c.start_time, reservations.c.end_time,
                reservations.c.status, users.c.real_name.label("user_name"),
            )
            .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
            .where(reservations.c.status.in_(["approved", "in_use"]))
            .where(reservations.c.end_time >= now_s)
            .order_by(reservations.c.start_time.asc()).limit(8)
        ).mappings().all()
        live = [dict(r) for r in live_rows]

        # 近 7 天预约排行
        book_rows = c.execute(
            select(reservations.c.equipment_id, reservations.c.equipment_name,
                   func.count().label("count"))
            .where(reservations.c.created_at >= cutoff)
            .where(reservations.c.status.notin_(["cancelled", "rejected"]))
            .group_by(reservations.c.equipment_id, reservations.c.equipment_name)
            .order_by(func.count().desc()).limit(5)
        ).mappings().all()
        top_booking = []
        for r in book_rows:
            item = dict(r)
            eq = eq_map.get(item.get("equipment_id")) or {}
            item["name"] = eq.get("name") or item.get("equipment_name") or ""
            item["category"] = eq.get("category") or ""
            top_booking.append(item)

        # 收藏排行
        fav_rows = c.execute(
            select(favorites.c.equipment_id, func.count().label("count"))
            .group_by(favorites.c.equipment_id)
            .order_by(func.count().desc()).limit(5)
        ).mappings().all()
        top_fav = []
        for r in fav_rows:
            eq = eq_map.get(r["equipment_id"]) or {}
            if eq:
                top_fav.append({"equipment_id": r["equipment_id"], "name": eq.get("name"),
                                "category": eq.get("category"), "count": r["count"]})

    return {
        "stats": {
            "total_equipment": len(eq_rows),
            "available": sum(1 for r in eq_rows if r["status"] == "available"),
            "week_reservations": week_res,
            "total_users": total_users,
            "total_reservations": total_res,
        },
        "categories": categories,
        "units": units,
        "live": live,
        "top_booking": top_booking,
        "top_favorites": top_fav,
    }


def recent_reservations() -> list:
    stmt = (
        select(
            reservations.c.id, reservations.c.start_time, reservations.c.end_time,
            reservations.c.status, reservations.c.equipment_name,
            users.c.real_name.label("user_name"), users.c.user_type.label("user_type"),
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .order_by(reservations.c.created_at.desc()).limit(8)
    )
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


def list_in_use() -> list:
    """当前使用中的预约（管理员看板「当前使用的设备」）。"""
    stmt = (
        select(
            reservations.c.id, reservations.c.equipment_name, reservations.c.start_time,
            reservations.c.end_time, reservations.c.checkin_at,
            users.c.real_name.label("user_name"), users.c.user_type.label("user_type"),
        )
        .select_from(reservations.join(users, users.c.id == reservations.c.user_id))
        .where(reservations.c.status == "in_use")
        .order_by(reservations.c.checkin_at.desc())
    )
    with app_engine.connect() as c:
        return [dict(r) for r in c.execute(stmt).mappings().all()]


# ----------------------------- 设置（admin 库） -----------------------------
def set_setting(key: str, value: str) -> None:
    with admin_engine.begin() as c:
        existing = c.execute(select(settings.c.key).where(settings.c.key == key)).first()
        if existing:
            c.execute(update(settings).where(settings.c.key == key).values(value=value, updated_at=now_str()))
        else:
            c.execute(insert(settings).values(key=key, value=value, updated_at=now_str()))


def get_setting(key: str):
    with admin_engine.connect() as c:
        r = c.execute(select(settings.c.value).where(settings.c.key == key)).first()
    return r.value if r else None


# ----------------------------- 初始化 / 种子 -----------------------------
def _columns(engine, table: str, schema: str = None) -> set:
    """返回某表当前列名集合（兼容 SQLite / Postgres）。"""
    if USE_PG:
        sch = schema or APP_SCHEMA
        with engine.connect() as c:
            rows = c.execute(text(
                f"SELECT column_name FROM information_schema.columns "
                f"WHERE table_schema='{sch}' AND table_name='{table}'"
            )).all()
        return {r[0] for r in rows}
    with engine.connect() as c:
        rows = c.execute(text(f"PRAGMA table_info({table})")).all()
    return {r[1] for r in rows}


def _migrate() -> None:
    """轻量迁移：为旧库 users/equipment 表补齐新列、创建新表（幂等，可重复执行）。"""
    # 新表：create_all 对已存在库也会自动补建
    favorites.create(app_engine, checkfirst=True)
    verify_codes.create(app_engine, checkfirst=True)
    repairs.create(app_engine, checkfirst=True)
    announcements.create(admin_engine, checkfirst=True)

    new_cols = {
        "email": "VARCHAR(120)",
        "user_type": "VARCHAR(20) DEFAULT 'internal'",
        "status": "VARCHAR(20) DEFAULT 'active'",
        "org_name": "VARCHAR(120)",
        "org_type": "VARCHAR(40)",
        "department": "VARCHAR(80)",
        "student_id": "VARCHAR(40)",
        "supervisor": "VARCHAR(64)",
        "email_verified": "INTEGER DEFAULT 0",
        "failed_attempts": "INTEGER DEFAULT 0",
        "locked_until": "VARCHAR(20)",
        "security_question": "VARCHAR(200)",
        "security_answer_hash": "VARCHAR(200)",
        "register_ip": "VARCHAR(64)",
        "privacy_consent_at": "VARCHAR(30)",
        "privacy_consent_version": "VARCHAR(20)",
    }
    existing = _columns(app_engine, "users")
    for col, ddl in new_cols.items():
        if col in existing:
            continue
        with app_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{APP_SCHEMA}"."users" ADD COLUMN {col} {ddl}'))
            else:
                c.execute(text(f"ALTER TABLE users ADD COLUMN {col} {ddl}"))
        print(f"[migrate] users 表新增列: {col}")

    eq_existing = _columns(admin_engine, "equipment", ADMIN_SCHEMA)
    if "category" not in eq_existing:
        with admin_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{ADMIN_SCHEMA}"."equipment" ADD COLUMN category VARCHAR(40) DEFAULT \'其他\''))
            else:
                c.execute(text("ALTER TABLE equipment ADD COLUMN category VARCHAR(40) DEFAULT '其他'"))
        print("[migrate] equipment 表新增列: category")

    # 设备展示资料：外观图/界面截图（二进制）、技术参数、联系方式
    blob_ddl = "BYTEA" if USE_PG else "BLOB"
    eq_new_cols = {
        "image_data": blob_ddl,
        "image_mime": "VARCHAR(40)",
        "screen_data": blob_ddl,
        "screen_mime": "VARCHAR(40)",
        "specs": "TEXT",
        "contact": "VARCHAR(200)",
        # 仪器档案（借鉴湖南大学大型仪器共享平台）
        "asset_no": "VARCHAR(64)",
        "spec": "VARCHAR(200)",
        "origin": "VARCHAR(64)",
        "manufacturer": "VARCHAR(120)",
        "belong_unit": "VARCHAR(120)",
        "use_nature": "VARCHAR(40)",
        "purchase_date": "VARCHAR(20)",
        "owner_phone": "VARCHAR(40)",
        "owner_email": "VARCHAR(120)",
        "fee_internal": "VARCHAR(120)",
        "fee_external": "VARCHAR(120)",
        "fee_note": "VARCHAR(200)",
        "features": "TEXT",
        "note_sample": "TEXT",
        "note_usage": "TEXT",
        "remark": "TEXT",
    }
    for col, ddl in eq_new_cols.items():
        if col in eq_existing:
            continue
        with admin_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{ADMIN_SCHEMA}"."equipment" ADD COLUMN {col} {ddl}'))
            else:
                c.execute(text(f"ALTER TABLE equipment ADD COLUMN {col} {ddl}"))
        print(f"[migrate] equipment 表新增列: {col}")

    rp_existing = _columns(app_engine, "repairs", APP_SCHEMA)
    if "pre_status" not in rp_existing:
        with app_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{APP_SCHEMA}"."repairs" ADD COLUMN pre_status VARCHAR(20)'))
            else:
                c.execute(text("ALTER TABLE repairs ADD COLUMN pre_status VARCHAR(20)"))
        print("[migrate] repairs 表新增列: pre_status")

    res_existing = _columns(app_engine, "reservations", APP_SCHEMA)
    if "code" not in res_existing:
        with app_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{APP_SCHEMA}"."reservations" ADD COLUMN code VARCHAR(32)'))
            else:
                c.execute(text("ALTER TABLE reservations ADD COLUMN code VARCHAR(32)"))
        print("[migrate] reservations 表新增列: code")

    if "pre_status" not in res_existing:
        with app_engine.begin() as c:
            if USE_PG:
                c.execute(text(f'ALTER TABLE "{APP_SCHEMA}"."reservations" ADD COLUMN pre_status VARCHAR(20)'))
            else:
                c.execute(text("ALTER TABLE reservations ADD COLUMN pre_status VARCHAR(20)"))
        print("[migrate] reservations 表新增列: pre_status")

    # 历史预约补编号（ER+创建日期+id 补零，保证唯一且可回溯）
    with app_engine.begin() as c:
        rows = c.execute(
            select(reservations.c.id, reservations.c.created_at).where(
                or_(reservations.c.code.is_(None), reservations.c.code == "")
            )
        ).all()
        for rid, created in rows:
            day = (created or now_str())[:10].replace("-", "")
            c.execute(update(reservations).where(reservations.c.id == rid)
                      .values(code="ER%s-%04d" % (day, rid)))
    if rows:
        print(f"[migrate] 已为 {len(rows)} 条历史预约补编号")


def _sync_admin_password() -> None:
    """设置了 ADMIN_PASSWORD 环境变量时，把现有 admin 账号密码同步为该值（幂等）。

    管理员账号在首次初始化时创建，此后 _seed 不会再改其密码；
    因此部署后再设置 ADMIN_PASSWORD 也需要能真正生效，这里在每次启动时对齐。
    同时清除旧版本可能写入 settings 表的明文口令。
    """
    set_setting("admin_password", "")
    pw = (os.environ.get("ADMIN_PASSWORD") or "").strip()
    if not pw:
        return
    with admin_engine.begin() as c:
        row = c.execute(
            select(admin_users).where(admin_users.c.username == "admin")
        ).mappings().first()
        if row is None:
            return
        target_hash = hash_pwd(pw)
        if row["password_hash"] != target_hash:
            c.execute(
                update(admin_users)
                .where(admin_users.c.id == row["id"])
                .values(password_hash=target_hash)
            )
            print("[init] 已按 ADMIN_PASSWORD 同步管理员账号密码")


def init_db() -> None:
    if USE_PG:
        for sch in (ADMIN_SCHEMA, APP_SCHEMA):
            with admin_engine.begin() as c:
                c.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{sch}"'))
    admin_meta.create_all(admin_engine)
    app_meta.create_all(app_engine)
    _migrate()
    _seed()
    _backfill_categories()
    _enrich_demo_equipment()
    _sync_admin_password()


def _seed() -> None:
    # 管理员：仅首次创建，生成强密码并持久化（解决“管理员账号不能让客户知道”）
    with admin_engine.connect() as c:
        has_admin = c.execute(select(admin_users.c.id).limit(1)).first()
    if not has_admin:
        pw = os.environ.get("ADMIN_PASSWORD") or secrets.token_hex(8).upper()
        with admin_engine.begin() as c:
            c.execute(insert(admin_users).values(
                username="admin", password_hash=hash_pwd(pw),
                display_name="系统管理员", created_at=now_str(),
            ))
        set_setting("admin_password", "")  # 不再把明文口令写入数据库设置表
        try:
            with open(os.path.join(DATA_DIR, "ADMIN_PASSWORD.txt"), "w", encoding="utf-8") as f:
                f.write(pw + "\n")
        except Exception:
            pass
        print("[init] 管理员初始密码已生成，请查看数据目录中的 ADMIN_PASSWORD.txt 并妥善保存")

    # 设备目录：仅首次填充示例设备（管理员可在后台任意增删改，属真实管理数据）
    with admin_engine.connect() as c:
        has_eq = c.execute(select(equipment.c.id).limit(1)).first()
    if not has_eq:
        sample = [
            ("扫描电子显微镜", "SU-70", "实验楼A座301", "available", "王教授", "高分辨形貌观测，需提前培训", "显微成像"),
            ("紫外可见分光光度计", "UV-2600", "实验楼B座102", "available", "陈老师", "常规吸光度测试", "光谱分析"),
            ("高速冷冻离心机", "CF16RX", "实验楼B座105", "maintenance", "陈老师", "转子维护中，暂停预约", "分离制备"),
            ("核磁共振波谱仪", "Bruker 400M", "实验楼C座201", "available", "赵研究员", "有机物结构鉴定", "波谱分析"),
            ("激光共聚焦显微镜", "LSM 880", "实验楼A座305", "available", "王教授", "活细胞成像", "显微成像"),
            ("气相色谱质谱联用仪", "GCMS-QP2020", "实验楼C座210", "disabled", "赵研究员", "待检定，暂不开放", "色谱质谱"),
        ]
        with admin_engine.begin() as c:
            for name, model, loc, st, mgr, desc, cat in sample:
                c.execute(insert(equipment).values(
                    name=name, model=model, location=loc, status=st,
                    manager=mgr, description=desc, category=cat, created_at=now_str(),
                ))

    # 首次初始化时写入一条平台公告，避免首页通知区空白
    with admin_engine.connect() as c:
        has_ann = c.execute(select(announcements.c.id).limit(1)).first()
    if not has_ann:
        create_announcement(
            "平台试运行与周末预约开放",
            "平台已开放仪器在线预约。周六、周日及节假日均可预约，请按设备排期选择空余时段。\n\n"
            "开始前 30 分钟以上可自助取消；不足 30 分钟需提交取消申请，由管理员审批。",
        )



# 示例设备档案：仅在字段为空或仍是初始占位文案时补齐，不覆盖管理员后续编辑。
_DEMO_DETAILS = {
    "扫描电子显微镜": dict(
        description="日立 SU-70 场发射扫描电子显微镜，用于材料表面形貌、断口和粉末颗粒的高分辨观察，配合能谱可完成微区元素分析。",
        features="超高分辨率场发射电子枪；低加速电压下可直接观察不导电样品；五轴样品台适合大尺寸与多角度观察；可扩展 EDS、STEM 与 EBIC 探测器。",
        specs="电子枪: 肖特基场发射\n分辨率: 1.0 nm @ 15 kV / 1.6 nm @ 1 kV\n加速电压: 0.5–30 kV\n放大倍率: 10×–100,000×\n样品台: 五轴，最大样品 110 mm\n探测器: SE / BSE / EDS\n真空系统: 涡轮分子泵 + 机械泵",
        contact="王教授 · 实验楼A座301 · 0574-8760 3011 · sem@lab.edu.cn",
        asset_no="SEM-2020-001", spec="SU-70", origin="日本", manufacturer="Hitachi",
        belong_unit="材料分析中心", use_nature="科研 / 教学", purchase_date="2020-09",
        owner_phone="0574-8760 3011", owner_email="sem@lab.edu.cn",
        fee_internal="校内 80 元/小时", fee_external="校外 160 元/小时", fee_note="含基础耗材；喷金/喷碳另计 30 元/次。",
        note_sample="粉末样品需分散后滴膜，块体样品不超过 10×10×5 mm；磁性样品请提前说明。",
        note_usage="首次使用须完成 2 小时培训并在管理员陪同下操作；换样前确认真空就绪。",
        remark="预约后请提前 10 分钟到实验楼A座301 登记。",
    ),
    "紫外可见分光光度计": dict(
        description="岛津 UV-2600 双光束紫外可见分光光度计，用于溶液吸光度、透过率与浓度定量，配积分球可测固体粉末和薄膜。",
        features="双光束光学系统，基线稳定；波长范围覆盖紫外到可见；谱带宽可调；支持积分球、多联池与软件定量。",
        specs="波长范围: 185–900 nm\n光谱带宽: 0.1–5 nm\n波长准确度: ±0.3 nm\n光度范围: -4–4 Abs\n扫描速度: 快 / 中 / 慢三档\n附件: 积分球、恒温池架",
        contact="陈老师 · 实验楼B座102 · 0574-8760 3102 · uv@lab.edu.cn",
        asset_no="UV-2019-002", spec="UV-2600", origin="日本", manufacturer="Shimadzu",
        belong_unit="光谱分析室", use_nature="科研 / 教学", purchase_date="2019-06",
        owner_phone="0574-8760 3102", owner_email="uv@lab.edu.cn",
        fee_internal="校内 20 元/小时", fee_external="校外 40 元/小时", fee_note="常规比色皿测试；积分球模式另计 30 元/次。",
        note_sample="溶液需过滤并避免气泡；固体薄膜尺寸不超过 40×40 mm。",
        note_usage="开机预热 20 分钟；更换光源后需由管理员重新校准。",
        remark="测试前后请清洁比色皿，废液按实验室规定回收。",
    ),
    "高速冷冻离心机": dict(
        description="日立 CF16RX 高速冷冻离心机，适用于细胞、蛋白、核酸等生物样品的低温分离与沉淀，转速与温度可精确设定。",
        features="最高 16,000 rpm；冷冻温控 4–40°C；多种角转子与水平转子可选；具备不平衡与超温保护。",
        specs="最高转速: 16,000 rpm\n最大离心力: 21,000 × g\n温度范围: 4–40°C\n容量: 4×100 mL（角转子）\n定时: 1–99 分钟\n安全保护: 不平衡、超温、门锁",
        contact="陈老师 · 实验楼B座105 · 0574-8760 3105 · centrifuge@lab.edu.cn",
        asset_no="CF-2018-003", spec="CF16RX", origin="日本", manufacturer="Hitachi",
        belong_unit="生物制备室", use_nature="科研 / 教学", purchase_date="2018-11",
        owner_phone="0574-8760 3105", owner_email="centrifuge@lab.edu.cn",
        fee_internal="校内 15 元/小时", fee_external="校外 30 元/小时", fee_note="转子与离心管自备；特殊转子请提前预约。",
        note_sample="样品必须对称配平；离心管需与转子匹配并检查密封。",
        note_usage="运行中不得开盖；异常震动立即按停止键并联系管理员。",
        remark="设备维护期间暂停预约，恢复时间以公告为准。",
    ),
    "核磁共振波谱仪": dict(
        description="Bruker Avance 400 MHz 核磁共振波谱仪，用于有机小分子结构鉴定、反应动力学与定量分析，支持多种一维和二维实验。",
        features="400 MHz UltraShield 超导磁体；BBFO 宽带探头；变温单元 -20–80°C；自动进样与 TopSpin 采集处理软件。",
        specs="磁场强度: 9.4 T\n共振频率: 400 MHz（1H）\n探头: BBFO 宽带正相\n变温范围: -20–80°C\n样品管: 5 mm\n溶剂: 常用氘代溶剂",
        contact="赵研究员 · 实验楼C座201 · 0574-8760 3201 · nmr@lab.edu.cn",
        asset_no="NMR-2021-004", spec="Bruker 400M", origin="德国", manufacturer="Bruker",
        belong_unit="波谱分析中心", use_nature="科研 / 教学", purchase_date="2021-03",
        owner_phone="0574-8760 3201", owner_email="nmr@lab.edu.cn",
        fee_internal="校内 60 元/小时", fee_external="校外 120 元/小时", fee_note="含常规 1H/13C 实验；二维谱与变温实验另计。",
        note_sample="样品需干燥、无顺磁杂质；氘代溶剂与内标自备，样品量不少于 10 mg。",
        note_usage="首次使用须完成安全培训；严禁擅自插入样品或调整磁体部分。",
        remark="预约时请在用途中注明实验类型（1H、13C 或二维）。",
    ),
    "激光共聚焦显微镜": dict(
        description="蔡司 LSM 880 激光共聚焦显微镜，用于活细胞、组织切片与荧光标记样品的二维/三维成像，支持多通道与时间序列采集。",
        features="多激光器配置；高数值孔径物镜；活细胞培养与温控模块；Z 轴层扫与三维重建。",
        specs="激光器: 405 / 488 / 561 / 640 nm\n物镜: 10×–100× 油镜/水镜\n扫描模式: 点扫描、共振扫描\nZ 轴步进: 最小 0.1 μm\n温控: 37°C、5% CO2（选配）",
        contact="王教授 · 实验楼A座305 · 0574-8760 3015 · confocal@lab.edu.cn",
        asset_no="LSM-2020-005", spec="LSM 880", origin="德国", manufacturer="Zeiss",
        belong_unit="显微成像中心", use_nature="科研 / 教学", purchase_date="2020-12",
        owner_phone="0574-8760 3015", owner_email="confocal@lab.edu.cn",
        fee_internal="校内 100 元/小时", fee_external="校外 200 元/小时", fee_note="含常规成像；活细胞培养与三维重建另计。",
        note_sample="玻底培养皿或载玻片需匹配物镜工作距离；荧光样品请避光保存。",
        note_usage="首次使用须完成培训；油镜使用后必须清洁，避免激光长时间照射同一点。",
        remark="预约时注明通道与物镜需求，便于管理员提前准备。",
    ),
    "气相色谱质谱联用仪": dict(
        description="岛津 GCMS-QP2020 气相色谱质谱联用仪，用于挥发性有机物分离与定性定量分析，适用于环境、材料与化工样品。",
        features="高灵敏度四极杆质谱；EI/CI 离子源；自动进样器；支持 Scan/SIM 同时采集。",
        specs="质量范围: m/z 10–1,000\n扫描速度: 最高 20,000 u/s\n离子源: EI / CI\n色谱柱: 毛细管柱（按方法配置）\n进样方式: 液体自动进样",
        contact="赵研究员 · 实验楼C座210 · 0574-8760 3210 · gcms@lab.edu.cn",
        asset_no="GCMS-2019-006", spec="GCMS-QP2020", origin="日本", manufacturer="Shimadzu",
        belong_unit="色谱质谱室", use_nature="科研 / 教学", purchase_date="2019-10",
        owner_phone="0574-8760 3210", owner_email="gcms@lab.edu.cn",
        fee_internal="校内 70 元/小时", fee_external="校外 140 元/小时", fee_note="含常规 EI 模式；衍生化与前处理另计。",
        note_sample="样品需过滤、无颗粒；高沸点或强基体样品请先与管理员沟通。",
        note_usage="设备检定期间暂停预约；更换色谱柱需管理员操作。",
        remark="待检定完成后开放，具体时间以公告为准。",
    ),
}

_DEMO_IMAGES = {
    "扫描电子显微镜": "sem.jpg",
    "紫外可见分光光度计": "uv.jpg",
    "高速冷冻离心机": "centrifuge.jpg",
    "核磁共振波谱仪": "nmr.jpg",
}


def _enrich_demo_equipment() -> None:
    """为示例设备补齐介绍、参数、联系方式和图片；已有非空内容不覆盖。"""
    text_cols = [
        "description", "specs", "contact", "asset_no", "spec", "origin", "manufacturer",
        "belong_unit", "use_nature", "purchase_date", "owner_phone", "owner_email",
        "fee_internal", "fee_external", "fee_note", "features", "note_sample",
        "note_usage", "remark",
    ]
    with admin_engine.begin() as c:
        for name, detail in _DEMO_DETAILS.items():
            row = c.execute(select(equipment).where(equipment.c.name == name)).mappings().first()
            if not row:
                continue
            vals = {}
            for col in text_cols:
                cur = row.get(col)
                if not cur or (col in ("description", "features") and len(str(cur).strip()) < 30):
                    if col in detail:
                        vals[col] = detail[col]
            if row.get("category") in (None, "", "其他"):
                vals["category"] = detail.get("category", "")
            fname = _DEMO_IMAGES.get(name)
            if fname and row.get("image_data") is None:
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed_images", fname)
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        vals["image_data"] = fh.read()
                    vals["image_mime"] = "image/jpeg"
            if vals:
                c.execute(update(equipment).where(equipment.c.id == row["id"]).values(**vals))


_CATEGORY_BY_NAME = {
    "扫描电子显微镜": "显微成像",
    "激光共聚焦显微镜": "显微成像",
    "紫外可见分光光度计": "光谱分析",
    "核磁共振波谱仪": "波谱分析",
    "气相色谱质谱联用仪": "色谱质谱",
    "高速冷冻离心机": "分离制备",
}


def _backfill_categories() -> None:
    """历史库里仍未分类的设备（category 为空或「其他」）按名称补齐分类，幂等。"""
    with admin_engine.begin() as c:
        for name, cat in _CATEGORY_BY_NAME.items():
            c.execute(
                update(equipment).where(and_(
                    equipment.c.name == name,
                    or_(equipment.c.category.is_(None), equipment.c.category == "",
                        equipment.c.category == "其他"),
                )).values(category=cat)
            )


if __name__ == "__main__":
    init_db()
    print("数据库初始化完成。use_pg =", USE_PG)
