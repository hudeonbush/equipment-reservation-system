"""实验设备预约系统 —— 后端 API（FastAPI + SQLAlchemy 双库）。

入口：
  - /api/*   业务接口
  - /         前端页面（由 FastAPI 直接托管 frontend 目录）

角色与库映射：
  - admin  管理员：账号在 admin 库；通过 /api/admin/login 独立登录；负责设备管理、预约审批、统计
  - user   预约人：账号在 app 库；通过 /api/register + /api/login；浏览设备、提交预约、查看我的预约

管理员审批的是 app 库里真实预约人的预约，不是模板数据。
"""
import os
import re
import time
import base64
import hashlib
from datetime import datetime, timedelta
from fastapi import FastAPI, Depends, HTTPException, Header, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

import db
import mailer

db.init_db()

app = FastAPI(title="实验设备预约系统", version="2.4.3")

# 使用须知：部署单位应通过环境变量填写真实主体与联系方式
PRIVACY_VERSION = (os.environ.get("PRIVACY_VERSION") or "2026-12-06.4").strip()
PRIVACY_EFFECTIVE = (os.environ.get("PRIVACY_EFFECTIVE") or "2026-12-06").strip()
PRIVACY_CONTROLLER = (os.environ.get("PRIVACY_CONTROLLER")
                      or "实验设备预约系统运营单位").strip()
PRIVACY_CONTACT = (os.environ.get("PRIVACY_CONTACT") or "设备管理员").strip()
PRIVACY_EMAIL = (os.environ.get("PRIVACY_EMAIL") or "").strip()
PRIVACY_PHONE = (os.environ.get("PRIVACY_PHONE") or "").strip()
CORS_ORIGINS = [o.strip() for o in (os.environ.get("ERS_CORS_ORIGINS") or "").split(",") if o.strip()]

@app.middleware("http")
async def no_cache_html(request: Request, call_next):
    """HTML/JS/CSS 不缓存，避免更新后浏览器仍显示旧界面。"""
    resp = await call_next(request)
    path = request.url.path
    if path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS or [],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Auth-Token", "Authorization"],
)


@app.get("/health")
def health():
    """健康检查（Render 等平台探活用）。"""
    return {"ok": True, "service": "equipment-reservation"}


@app.get("/api/privacy-meta")
def privacy_meta():
    """公开的隐私告知元信息：版本、生效日期、运营者与权利请求联系方式。"""
    return {
        "version": PRIVACY_VERSION,
        "effective_date": PRIVACY_EFFECTIVE,
        "controller": PRIVACY_CONTROLLER,
        "contact": PRIVACY_CONTACT,
        "email": PRIVACY_EMAIL,
        "phone": PRIVACY_PHONE,
    }


# ----------------------------- 鉴权辅助 -----------------------------
def _extract_token(authorization: str = "", x_auth_token: str = "") -> str:
    """令牌放在自定义头 X-Auth-Token（部署平台会覆盖 Authorization，故不用它）；
    本地开发仍兼容 Authorization: Bearer <token>。"""
    raw = (x_auth_token or "").strip() or (authorization or "").strip()
    if not raw:
        raise HTTPException(status_code=401, detail="未登录或登录已过期")
    if raw.startswith("Bearer "):
        raw = raw[7:].strip()
    return raw


def get_current_user(
    authorization: str = Header(default=""), x_auth_token: str = Header(default="")
) -> dict:
    token = _extract_token(authorization, x_auth_token)
    s = db.get_session(token)
    if not s:
        raise HTTPException(status_code=401, detail="会话无效")
    if s["expires_at"] and s["expires_at"] < db.now_str():
        raise HTTPException(status_code=401, detail="登录已过期")
    # 按角色从正确的库取主体
    subject = db.get_admin_by_id(s["user_id"]) if s["role"] == "admin" else db.get_user_by_id(s["user_id"])
    if not subject:
        raise HTTPException(status_code=401, detail="用户不存在")
    subject["role"] = s["role"]
    return subject


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def _public_user(u: dict) -> dict:
    """对外输出的用户对象：剔除口令、密保答案哈希、注册 IP 等敏感字段。"""
    if not u:
        return {}
    hidden = ("password_hash", "security_answer_hash", "register_ip")
    out = {k: v for k, v in u.items() if k not in hidden}
    return out


def _public_list(rows: list) -> list:
    return [_public_user(r) for r in rows]


# ----------------------------- 请求体 -----------------------------
class RegisterIn(BaseModel):
    username: str
    password: str
    real_name: str = ""
    phone: str = ""
    email: str
    user_type: str = "internal"  # internal 校内 / external 校外
    org_name: str = ""           # 校外：单位名称
    org_type: str = ""           # 校外：单位类型（高校/科研院所/企业/其他）
    department: str = ""         # 校内：院系
    student_id: str = ""         # 校内：学号/工号
    supervisor: str = ""         # 导师/课题组负责人
    # 账号安全：密保提问（替代短信/邮箱验证码）
    security_question: str = ""
    security_answer: str = ""
    # 个人信息保护：注册时必须明确勾选同意，且告知版本必须是当前版本
    privacy_consent: bool = False
    privacy_version: str = ""

    @field_validator("username")
    @classmethod
    def _u(cls, v):
        if len(v) < 3:
            raise ValueError("用户名至少 3 个字符")
        return v

    @field_validator("password")
    @classmethod
    def _p(cls, v):
        if len(v) < 6:
            raise ValueError("密码至少 6 个字符")
        return v

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        if not v or "@" not in v or "." not in v:
            raise ValueError("请填写有效邮箱")
        return v.strip().lower()

    @field_validator("security_question")
    @classmethod
    def _sq(cls, v):
        if not v or len(v.strip()) < 2:
            raise ValueError("请选择或填写密保问题")
        return v.strip()

    @field_validator("security_answer")
    @classmethod
    def _sa(cls, v):
        if not v or len(v.strip()) < 2:
            raise ValueError("密保答案至少 2 个字符")
        return v.strip()

    @field_validator("privacy_consent")
    @classmethod
    def _privacy_consent(cls, v):
        if not v:
            raise ValueError("请先阅读并勾选同意《使用须知》")
        return True

    @field_validator("privacy_version")
    @classmethod
    def _privacy_version(cls, v):
        if (v or "").strip() != PRIVACY_VERSION:
            raise ValueError("使用须知版本已更新，请刷新页面后重新确认")
        return PRIVACY_VERSION

    @field_validator("user_type")
    @classmethod
    def _t(cls, v):
        if v not in ("internal", "external"):
            raise ValueError("用户类型必须为 internal(校内) 或 external(校外)")
        return v


class LoginIn(BaseModel):
    username: str
    password: str


class EquipmentIn(BaseModel):
    name: str
    category: str = "其他"
    model: str = ""
    location: str = ""
    status: str = "available"
    manager: str = ""
    description: str = ""
    # 展示资料：技术参数（多行「参数名: 值」）、联系方式（电话/邮箱/办公室）
    specs: str = ""
    contact: str = ""
    # 仪器档案（借鉴湖南大学大型仪器共享平台）
    asset_no: str = ""
    spec: str = ""
    origin: str = ""
    manufacturer: str = ""
    belong_unit: str = ""
    use_nature: str = ""
    purchase_date: str = ""
    owner_phone: str = ""
    owner_email: str = ""
    fee_internal: str = ""
    fee_external: str = ""
    fee_note: str = ""
    # 技术资料分区
    features: str = ""
    note_sample: str = ""
    note_usage: str = ""
    remark: str = ""
    # 图片以 dataURL/base64 提交；留空表示保持原图不变，clear_* 表示删除原图
    image_b64: str = ""
    image_mime: str = ""
    screen_b64: str = ""
    screen_mime: str = ""
    clear_image: bool = False
    clear_screen: bool = False


class ReservationIn(BaseModel):
    equipment_id: int
    start_time: str
    end_time: str
    purpose: str = ""


class ApproveIn(BaseModel):
    note: str = ""


_IMG_MAX_BYTES = 3 * 1024 * 1024
_IMG_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}


def _decode_img(b64: str, mime: str):
    """把前端上传的 dataURL/base64 解成二进制；非法数据直接拒绝。"""
    raw = (b64 or "").strip()
    if not raw:
        return None, None
    if raw.startswith("data:"):
        head, _, payload = raw.partition(",")
        m = re.match(r"data:([^;]+)", head)
        if m:
            mime = m.group(1)
        raw = payload
    try:
        data = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="图片数据无法解析，请重新上传")
    if not data:
        return None, None
    if len(data) > _IMG_MAX_BYTES:
        raise HTTPException(status_code=413, detail="图片过大，请压缩到 3MB 以内再上传")
    if (mime or "").lower() not in _IMG_MIMES:
        mime = "image/png"
    return data, ("image/jpeg" if mime.lower() == "image/jpg" else mime.lower())


def _equip_fields(body: EquipmentIn) -> dict:
    f = {
        "name": body.name, "category": body.category, "model": body.model,
        "location": body.location, "status": body.status, "manager": body.manager,
        "description": body.description,
        "specs": (body.specs or "").strip()[:4000],
        "contact": (body.contact or "").strip()[:200],
        # 仪器档案与收费标准
        "asset_no": (body.asset_no or "").strip()[:64],
        "spec": (body.spec or "").strip()[:200],
        "origin": (body.origin or "").strip()[:64],
        "manufacturer": (body.manufacturer or "").strip()[:120],
        "belong_unit": (body.belong_unit or "").strip()[:120],
        "use_nature": (body.use_nature or "").strip()[:40],
        "purchase_date": (body.purchase_date or "").strip()[:20],
        "owner_phone": (body.owner_phone or "").strip()[:40],
        "owner_email": (body.owner_email or "").strip()[:120],
        "fee_internal": (body.fee_internal or "").strip()[:120],
        "fee_external": (body.fee_external or "").strip()[:120],
        "fee_note": (body.fee_note or "").strip()[:200],
        # 技术资料分区
        "features": (body.features or "").strip()[:4000],
        "note_sample": (body.note_sample or "").strip()[:4000],
        "note_usage": (body.note_usage or "").strip()[:4000],
        "remark": (body.remark or "").strip()[:4000],
    }
    img, mime = _decode_img(body.image_b64, body.image_mime)
    if img:
        f["image_data"], f["image_mime"] = img, mime
    elif body.clear_image:
        f["image_data"], f["image_mime"] = None, None
    scr, smime = _decode_img(body.screen_b64, body.screen_mime)
    if scr:
        f["screen_data"], f["screen_mime"] = scr, smime
    elif body.clear_screen:
        f["screen_data"], f["screen_mime"] = None, None
    return f


# ----------------------------- 鉴权接口 -----------------------------
def _code_hash(code: str) -> str:
    return hashlib.sha256(f"ers_code:{code}".encode()).hexdigest()


class SendCodeIn(BaseModel):
    email: str
    purpose: str = "register"  # register 注册 / reset 找回密码
    lang: str = "zh-CN"        # 邮件语言：zh-CN / zh-TW / en

    @field_validator("lang")
    @classmethod
    def _l(cls, v):
        return v if v in ("zh-CN", "zh-TW", "en") else "zh-CN"

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        if not v or "@" not in v or "." not in v:
            raise ValueError("请填写有效邮箱")
        return v.strip().lower()

    @field_validator("purpose")
    @classmethod
    def _p(cls, v):
        if v not in ("register", "reset"):
            raise ValueError("purpose 必须为 register 或 reset")
        return v


# 发码频控：同邮箱 60s 冷却（落库判断，重启仍有效）+ 同 IP 每小时 10 次 / 每日 30 次（进程内）
_CODE_HITS: dict = {}
_CODE_COOLDOWN = 60
_IP_HOURLY_LIMIT = 10
_IP_DAILY_LIMIT = 30


def _check_send_rate(email: str, purpose: str, ip: str) -> None:
    wait = db.seconds_since_last_code(email, purpose)
    if wait < _CODE_COOLDOWN:
        raise HTTPException(
            status_code=429,
            detail=f"发送过于频繁，请 {max(1, _CODE_COOLDOWN - wait)} 秒后再试",
        )
    now = time.time()
    hits = [t for t in _CODE_HITS.get(ip, []) if now - t < 86400]
    if sum(1 for t in hits if now - t < 3600) >= _IP_HOURLY_LIMIT:
        raise HTTPException(status_code=429, detail="请求过于频繁，请 1 小时后再试")
    if len(hits) >= _IP_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="今日发送次数已达上限，请明天再试")
    hits.append(now)
    _CODE_HITS[ip] = hits


@app.post("/api/send-code")
def send_code(body: SendCodeIn, request: Request):
    """发送邮箱验证码（注册 / 找回密码）。

    未配置邮件或发送失败时返回 503，不把验证码回显给调用方；
    只有显式 ERS_DEV_MODE=1 且请求来自本机时才返回 dev_code，供本地联调。
    频控：同邮箱 60 秒冷却 + 同 IP 每小时 10 次 / 每日 30 次。
    """
    email = body.email
    _check_send_rate(email, body.purpose, (request.client.host if request.client else "unknown"))
    if body.purpose == "register":
        if db.get_user_by_email(email):
            raise HTTPException(status_code=409, detail="该邮箱已被注册，可直接登录或找回密码")
    else:
        if not db.get_user_by_email(email):
            raise HTTPException(status_code=404, detail="该邮箱未注册")
    code = mailer.gen_code()
    expires = (datetime.now() + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    db.set_verify_code(email, body.purpose, _code_hash(code), expires)
    sent = mailer.send_code(email, code, body.purpose, lang=body.lang)
    if not sent:
        # 生产环境绝不把验证码回显给调用方；只有显式开发模式 + 本机请求才允许联调
        client_host = (request.client.host if request.client else "")
        if mailer.DEV_MODE and client_host in ("127.0.0.1", "localhost", "::1"):
            return {"ok": True, "message": "开发模式：验证码仅用于本机联调", "dev_mode": True, "dev_code": code}
        raise HTTPException(status_code=503, detail="邮件服务未配置或发送失败，请联系管理员")
    return {"ok": True, "message": "验证码已发送，10 分钟内有效", "dev_mode": False}


def _answer_hash(ans: str) -> str:
    """密保答案归一化哈希：忽略大小写与空白，避免用户因空格/大小写打不开账号。"""
    norm = "".join((ans or "").strip().lower().split())
    return hashlib.sha256(f"ers_ans:{norm}".encode()).hexdigest()


# 同一 IP 允许注册的账号上限（默认 1，即一个网络只能注册一个账号）
# 校园网/实验室常共用一个出口 IP，默认放宽到 30，避免第二个同学注册就被拒
IP_REG_LIMIT = int(os.environ.get("ERS_IP_REG_LIMIT", "30"))


@app.post("/api/register")
def register(body: RegisterIn, request: Request):
    """注册预约账号。

    账号安全口径（按要求取消短信/邮箱验证码）：
      - 密保提问：注册时必填，作为找回密码的凭证；
      - 唯一 IP 频控：同一 IP 注册数量达上限即拒绝，防止批量注册；
      - 校内用户与校外用户注册后都进入待审核，管理员激活后才能预约。
    """
    # 隐私同意是注册的前置条件；即使请求体缺省这两个字段也必须拦下
    if not body.privacy_consent:
        raise HTTPException(status_code=422, detail="请先阅读并勾选同意《使用须知》")
    if (body.privacy_version or "").strip() != PRIVACY_VERSION:
        raise HTTPException(status_code=422, detail="使用须知版本已更新，请刷新页面后重新确认")
    if body.username.strip().lower() == "admin" or db.get_admin(body.username):
        raise HTTPException(status_code=400, detail="管理员账号为系统保留，不能注册")
    if db.username_exists(body.username):
        raise HTTPException(status_code=409, detail="用户名已存在")
    if db.get_user_by_email(body.email):
        raise HTTPException(status_code=409, detail="该邮箱已被注册")
    client_ip = ((request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
                 or (request.client.host if request.client else ""))
    if db.count_users_by_ip(client_ip) >= IP_REG_LIMIT:
        raise HTTPException(
            status_code=429,
            detail=f"该网络已注册过账号（同一 IP 上限 {IP_REG_LIMIT} 个），不能重复注册，请联系管理员")
    is_external = body.user_type == "external"
    status = "pending"
    uid = db.create_user(
        body.username, body.password, body.real_name, body.phone,
        user_type=body.user_type, status=status, email=body.email,
        org_name=body.org_name, org_type=body.org_type,
        department=body.department, student_id=body.student_id,
        supervisor=body.supervisor,
        security_question=body.security_question,
        security_answer_hash=_answer_hash(body.security_answer),
        register_ip=client_ip,
        privacy_consent_at=db.now_str(),
        privacy_consent_version=body.privacy_version,
    )
    msg = "注册成功，请等待管理员审核激活后预约"
    return {"ok": True, "user_id": uid, "message": msg, "status": status}


class ResetBySecurityIn(BaseModel):
    username: str
    answer: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _p(cls, v):
        if len(v) < 6:
            raise ValueError("新密码至少 6 个字符")
        return v

    @field_validator("answer")
    @classmethod
    def _a(cls, v):
        if not v or len(v.strip()) < 2:
            raise ValueError("请填写密保答案")
        return v.strip()


@app.get("/api/security-question")
def security_question(username: str):
    """找回密码第一步：按用户名取出密保问题（不返回任何其他信息）。"""
    u = db.get_user(username)
    if not u or not u.get("security_answer_hash"):
        raise HTTPException(status_code=404, detail="该账号未设置密保问题，请联系管理员重置密码")
    return {"ok": True, "username": u["username"], "security_question": u.get("security_question") or "密保问题"}


@app.post("/api/reset-by-security")
def reset_by_security(body: ResetBySecurityIn):
    """找回密码第二步：密保答案正确即重置密码；错误计入失败次数，5 次锁定 15 分钟。"""
    u = db.get_user(body.username)
    if not u or not u.get("security_answer_hash"):
        raise HTTPException(status_code=404, detail="该账号未设置密保问题，请联系管理员重置密码")
    if db.user_locked(u):
        raise HTTPException(status_code=403, detail="账号已锁定（多次密保答案错误），请 15 分钟后再试")
    if _answer_hash(body.answer) != u["security_answer_hash"]:
        locked = db.record_login_fail(u["id"])
        msg = "账号已锁定 15 分钟（多次密保答案错误）" if locked else "密保答案不正确"
        raise HTTPException(status_code=400, detail=msg)
    db.reset_user_password(u["id"], body.new_password)
    return {"ok": True, "message": "密码已重置，请用新密码登录"}


class ForgotPasswordIn(BaseModel):
    email: str
    code: str
    new_password: str

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        if not v or "@" not in v or "." not in v:
            raise ValueError("请填写有效邮箱")
        return v.strip().lower()

    @field_validator("code")
    @classmethod
    def _c(cls, v):
        if not v or len(v) != 6 or not v.isdigit():
            raise ValueError("验证码为 6 位数字")
        return v

    @field_validator("new_password")
    @classmethod
    def _p(cls, v):
        if len(v) < 6:
            raise ValueError("新密码至少 6 个字符")
        return v


@app.post("/api/forgot-password")
def forgot_password(body: SendCodeIn, request: Request):
    """忘记密码：向注册邮箱发送重置验证码；发送失败返回 503，不回显验证码。"""
    u = db.get_user_by_email(body.email)
    if not u:
        raise HTTPException(status_code=404, detail="该邮箱未注册")
    code = mailer.gen_code()
    expires = (datetime.now() + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    db.set_verify_code(body.email, "reset", _code_hash(code), expires)
    sent = mailer.send_code(body.email, code, "reset", lang=body.lang)
    if not sent:
        client_host = (request.client.host if request.client else "")
        if mailer.DEV_MODE and client_host in ("127.0.0.1", "localhost", "::1"):
            return {"ok": True, "message": "开发模式：验证码仅用于本机联调", "dev_mode": True, "dev_code": code}
        raise HTTPException(status_code=503, detail="邮件服务未配置或发送失败，请联系管理员")
    return {"ok": True, "message": "重置验证码已发送，10 分钟内有效", "dev_mode": False}


@app.post("/api/reset-password")
def reset_password(body: ForgotPasswordIn):
    """重置密码：验证邮箱验证码后设置新密码。"""
    u = db.get_user_by_email(body.email)
    if not u:
        raise HTTPException(status_code=404, detail="该邮箱未注册")
    if not db.check_verify_code(body.email, "reset", _code_hash(body.code)):
        raise HTTPException(status_code=400, detail="验证码错误或已过期，请重新获取")
    db.reset_user_password(u["id"], body.new_password)
    return {"ok": True, "message": "密码已重置，请用新密码登录"}


@app.post("/api/login")
def login(body: LoginIn):
    """预约人登录（只校验 app 库用户，管理员无法从此入口登录）。

    账号安全（借鉴毕设登录日志与防爆破）：连续 5 次密码错误锁定 15 分钟。
    """
    u = db.get_user(body.username)
    if not u:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if db.user_locked(u):
        raise HTTPException(status_code=403, detail="账号已锁定（多次密码错误），请 15 分钟后再试")
    if not db.verify_pwd(body.password, u["password_hash"]):
        locked = db.record_login_fail(u["id"])
        if locked:
            raise HTTPException(status_code=403, detail="账号已锁定 15 分钟（多次密码错误），请稍后再试")
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    db.reset_login_fails(u["id"])
    if u["status"] == "pending":
        raise HTTPException(status_code=403, detail="账号正在审核中，请等待管理员激活")
    if u["status"] == "rejected":
        raise HTTPException(status_code=403, detail="注册申请未通过审核，请联系管理员")
    if u["status"] == "disabled":
        raise HTTPException(status_code=403, detail="账号已被禁用，请联系管理员")
    if u["status"] == "cancelled":
        raise HTTPException(status_code=403, detail="账号已注销，无法登录")
    token = db.new_token()
    db.create_session(token, u["id"], "user")
    u["role"] = "user"
    return {"token": token, "user": _public_user(u)}


@app.post("/api/admin/login")
def admin_login(body: LoginIn):
    """管理员独立登录（校验 admin 库账号）。"""
    a = db.get_admin(body.username)
    if not a or not db.verify_pwd(body.password, a["password_hash"]):
        raise HTTPException(status_code=401, detail="管理员账号或密码错误")
    token = db.new_token()
    db.create_session(token, a["id"], "admin")
    a["role"] = "admin"
    return {"token": token, "user": _public_user(a)}


@app.post("/api/logout")
def logout(authorization: str = Header(default=""), x_auth_token: str = Header(default="")):
    raw = (x_auth_token or "").strip() or (authorization or "").strip()
    if raw:
        if raw.startswith("Bearer "):
            raw = raw[7:].strip()
        db.delete_session(raw)
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(get_current_user)):
    return _public_user(user)


# ----------------------------- 用户管理（管理员，借鉴佰能「用户管理」/ NEMO Accounts） -----------------------------
@app.get("/api/users")
def list_users(
    user_type: str = "", status: str = "", kw: str = "", admin: dict = Depends(require_admin)
):
    """管理员查看全部预约账号，可按 类型(校内/校外)/状态/关键词 筛选。"""
    return _public_list(db.list_users(user_type, status, kw))


@app.post("/api/users/{uid}/approve")
def approve_user(uid: int, admin: dict = Depends(require_admin)):
    """审核通过：激活校外用户（pending -> active）。"""
    u = db.get_user_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u["status"] != "pending":
        raise HTTPException(status_code=400, detail="仅待审核账号可激活")
    db.set_user_status(uid, "active")
    return {"ok": True, "message": f"已激活 {u['real_name'] or u['username']} 的账号"}


@app.post("/api/users/{uid}/reject")
def reject_user(uid: int, admin: dict = Depends(require_admin)):
    """驳回校外注册申请（pending -> rejected）。"""
    u = db.get_user_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u["status"] != "pending":
        raise HTTPException(status_code=400, detail="仅待审核账号可驳回")
    db.set_user_status(uid, "rejected")
    return {"ok": True, "message": "已驳回该注册申请"}


@app.post("/api/users/{uid}/toggle")
def toggle_user(uid: int, admin: dict = Depends(require_admin)):
    """启用 / 禁用账号（active <-> disabled）。"""
    u = db.get_user_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u["status"] == "cancelled":
        raise HTTPException(status_code=400, detail="账号已注销，不能启用")
    new_status = "active" if u["status"] == "disabled" else "disabled"
    db.set_user_status(uid, new_status)
    return {"ok": True, "status": new_status, "message": "已启用" if new_status == "active" else "已禁用"}


@app.post("/api/users/{uid}/cancel-account")
def cancel_user_account(uid: int, admin: dict = Depends(require_admin)):
    """注销预约账号：保留历史审计记录，清除登录会话，注销后不可登录。"""
    u = db.get_user_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u["status"] == "cancelled":
        return {"ok": True, "status": "cancelled", "message": "该账号已注销"}
    db.cancel_user_account(uid)
    return {"ok": True, "status": "cancelled", "message": f"已注销 {u['real_name'] or u['username']} 的账号"}


class ResetPwdIn(BaseModel):
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _p(cls, v):
        if len(v) < 6:
            raise ValueError("新密码至少 6 个字符")
        return v


@app.post("/api/users/{uid}/reset-password")
def reset_password(uid: int, body: ResetPwdIn, admin: dict = Depends(require_admin)):
    """管理员重置用户密码。"""
    u = db.get_user_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    db.reset_user_password(uid, body.new_password)
    return {"ok": True, "message": f"已重置 {u['real_name'] or u['username']} 的密码"}


# ----------------------------- 设备收藏（借鉴佰能「设备收藏」红心） -----------------------------
@app.get("/api/favorites")
def my_favorites(user: dict = Depends(get_current_user)):
    """当前用户收藏的设备 id 列表。"""
    return {"ids": db.list_favorites(user["id"])}


@app.post("/api/favorites/{eid}")
def add_favorite(eid: int, user: dict = Depends(get_current_user)):
    eq = db.get_equipment(eid)
    if not eq:
        raise HTTPException(status_code=404, detail="设备不存在")
    if not db.is_favorite(user["id"], eid):
        db.add_favorite(user["id"], eid)
    return {"ok": True}


@app.delete("/api/favorites/{eid}")
def remove_favorite(eid: int, user: dict = Depends(get_current_user)):
    db.remove_favorite(user["id"], eid)
    return {"ok": True}


# ----------------------------- 设备接口（目录在 admin 库） -----------------------------
@app.get("/api/equipment")
def list_equipment(kw: str = "", status: str = "", category: str = "", unit: str = "",
                   user: dict = Depends(get_current_user)):
    return db.list_equipment(kw, status, category, unit)


@app.get("/api/equipment-categories")
def equipment_categories(user: dict = Depends(get_current_user)):
    return {"categories": db.equipment_categories()}


def mask_name(name: str) -> str:
    """预约人姓名脱敏：保留姓，其余用 * 代替（张三→张*，欧阳小明→欧**）。"""
    n = (name or "").strip()
    if not n:
        return "预约用户"
    if len(n) <= 1:
        return n + "*"
    return n[0] + "*" * (len(n) - 1)


def is_self_booking(user: dict, row: dict) -> bool:
    return bool(row.get("user_id")) and row.get("user_id") == user.get("id")


@app.get("/api/home")
def home(user: dict = Depends(get_current_user)):
    """预约人门户首页：平台概览、平台矩阵、分类、实时动态和近 7 天排行。"""
    data = db.home_snapshot()
    data["notices"] = db.list_announcements(active_only=True)
    # 实时动态只展示脱敏姓名，绝不返回账号、学号、联系方式与用途
    for r in data.get("live", []):
        r["user_name"] = mask_name(r.get("user_name"))
        for k in ("username", "student_id", "department", "phone", "email",
                  "org_name", "org_type", "supervisor", "user_id", "purpose"):
            r.pop(k, None)
    return data


@app.get("/api/equipment/{eid}/schedule")
def equipment_schedule_api(eid: int, start: str = "", end: str = "",
                           user: dict = Depends(get_current_user)):
    """设备排期表数据。

    - 管理员：返回完整身份（姓名、账号、学号/工号、院系、电话、用途、预约号）
    - 普通用户：姓名脱敏、隐藏学号/院系/电话/用途，仅保留时段与状态；本人预约标记 mine=True
    """
    eq = db.get_equipment(eid)
    if not eq:
        raise HTTPException(status_code=404, detail="设备不存在")
    rows = db.equipment_schedule(eid, days=21 if (start or end) else 7, start=start, end=end)
    is_admin = user.get("role") == "admin"
    out = []
    for r in rows:
        item = dict(r)
        mine = (not is_admin) and is_self_booking(user, item)
        if not is_admin:
            item["user_name"] = mask_name(item.get("user_name"))
            for k in ("username", "student_id", "department", "phone", "email",
                      "org_name", "org_type", "supervisor"):
                item.pop(k, None)
            item["purpose"] = ""
            item["user_id"] = None
        item["mine"] = mine
        out.append(item)
    return {
        "equipment": {"id": eq.get("id"), "name": eq.get("name"), "status": eq.get("status"),
                      "location": eq.get("location"), "manager": eq.get("manager")},
        "viewer": "admin" if is_admin else "user",
        "list": out,
    }


@app.get("/api/equipment/{eid}")
def equipment_detail(eid: int, user: dict = Depends(get_current_user)):
    """设备详情：档案信息 + 使用统计 + 未来排期 + 使用历史 + 同类仪器。"""
    eq = db.get_equipment(eid)
    if not eq:
        raise HTTPException(status_code=404, detail="设备不存在")
    is_admin = user.get("role") == "admin"
    schedule = db.equipment_schedule(eid)
    history = db.equipment_usage_history(eid)
    if not is_admin:  # 用户端不暴露他人身份：姓名脱敏，账号/学号/院系/电话/邮箱/用途全部清空
        for r in schedule:
            r["user_name"] = mask_name(r.get("user_name"))
            for k in ("username", "student_id", "department", "phone", "email",
                      "org_name", "org_type", "supervisor", "user_id"):
                r.pop(k, None)
            r["purpose"] = ""
        for r in history:
            r["user_name"] = mask_name(r.get("user_name"))
            for k in ("username", "student_id", "department", "phone", "email",
                      "org_name", "org_type", "supervisor", "user_id"):
                r.pop(k, None)
            r["purpose"] = ""
    eq["schedule"] = schedule
    eq["usage_history"] = history
    eq["stats"] = db.equipment_stats(eid)
    eq["similar"] = db.similar_equipment(eid, eq.get("category") or "")
    return eq


@app.get("/api/equipment/{eid}/image", include_in_schema=False)
def equipment_image(eid: int, kind: str = "device"):
    """设备展示图：kind=device 设备外观图 / kind=screen 平台界面截图。"""
    data, mime = db.get_equipment_image(eid, "screen" if kind == "screen" else "device")
    if not data:
        raise HTTPException(status_code=404, detail="该设备尚未上传图片")
    return Response(content=data, media_type=mime,
                    headers={"Cache-Control": "no-cache"})


@app.post("/api/equipment")
def create_equipment(body: EquipmentIn, admin: dict = Depends(require_admin)):
    return {"ok": True, "id": db.create_equipment(**_equip_fields(body))}


@app.put("/api/equipment/{eid}")
def update_equipment(eid: int, body: EquipmentIn, admin: dict = Depends(require_admin)):
    rc = db.update_equipment(eid, **_equip_fields(body))
    if rc == 0:
        raise HTTPException(status_code=404, detail="设备不存在")
    return {"ok": True}


@app.delete("/api/equipment/{eid}")
def delete_equipment(eid: int, admin: dict = Depends(require_admin)):
    if db.has_active_reservations(eid):
        raise HTTPException(status_code=409, detail="该设备存在进行中的预约，无法删除")
    db.delete_equipment_row(eid)
    return {"ok": True}


# ----------------------------- 通知公告（借鉴毕设公告模块） -----------------------------
class AnnouncementIn(BaseModel):
    title: str
    content: str = ""


@app.get("/api/announcements")
def announcements(user: dict = Depends(get_current_user)):
    if user.get("role") == "admin":
        return {"list": db.list_announcements(active_only=False)}
    return {"list": db.list_announcements(active_only=True)}


@app.post("/api/announcements")
def create_announcement(body: AnnouncementIn, admin: dict = Depends(require_admin)):
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="公告标题不能为空")
    return {"ok": True, "id": db.create_announcement(body.title.strip(), body.content)}


@app.put("/api/announcements/{aid}/toggle")
def toggle_announcement(aid: int, admin: dict = Depends(require_admin)):
    a = db.get_announcement(aid)
    if not a:
        raise HTTPException(status_code=404, detail="公告不存在")
    db.set_announcement_active(aid, 0 if a["active"] else 1)
    return {"ok": True}


@app.delete("/api/announcements/{aid}")
def delete_announcement(aid: int, admin: dict = Depends(require_admin)):
    db.delete_announcement(aid)
    return {"ok": True}


# ----------------------------- 设备报修（借鉴毕设设备报障流程） -----------------------------
class RepairIn(BaseModel):
    equipment_id: int
    issue: str


class RepairHandleIn(BaseModel):
    note: str = ""
    status: str = "handling"  # handling 处理中 / fixed 已修复（恢复设备可用）


@app.post("/api/repairs")
def create_repair(body: RepairIn, user: dict = Depends(get_current_user)):
    if user["status"] != "active":
        raise HTTPException(status_code=403, detail="账号未激活，暂不能报修")
    if not body.issue.strip():
        raise HTTPException(status_code=400, detail="请填写故障描述")
    eq = db.get_equipment(body.equipment_id)
    if not eq:
        raise HTTPException(status_code=404, detail="设备不存在")
    rid = db.create_repair(user["id"], eq["id"], eq["name"], body.issue.strip(),
                           pre_status=eq["status"])
    # 报修即标记设备维护中，避免他人继续预约故障设备
    if eq["status"] == "available":
        db.update_equipment(eq["id"], status="maintenance")
    return {"ok": True, "id": rid, "message": "报修已提交，设备将暂停预约等待维修"}


@app.get("/api/repairs")
def repairs(status: str = "", user: dict = Depends(get_current_user)):
    """管理员：全部报修（可筛选）；普通用户：自己的报修。"""
    if user.get("role") == "admin":
        rows = db.list_repairs(status)
        for r in rows:
            u = db.get_user_by_id(r["user_id"])
            r["user_name"] = (u or {}).get("real_name", "")
        return {"list": rows}
    return {"list": db.list_my_repairs(user["id"])}


@app.put("/api/repairs/{rid}/handle")
def handle_repair(rid: int, body: RepairHandleIn, admin: dict = Depends(require_admin)):
    """处理报修：处理中 / 已修复（修复后设备恢复可预约）。"""
    r = db.get_repair(rid)
    if not r:
        raise HTTPException(status_code=404, detail="报修记录不存在")
    db.set_repair_status(rid, body.status, handler=admin.get("display_name") or admin.get("username", ""), note=body.note)
    if body.status == "fixed":
        # 按报修前状态回滚：停用/报废的设备不会因为“已修复”被误开放
        pre = (r.get("pre_status") or "").strip()
        cur = (db.get_equipment(r["equipment_id"]) or {}).get("status", "")
        target = pre or ("available" if cur == "maintenance" else (cur or "available"))
        db.update_equipment(r["equipment_id"], status=target)
    elif body.status == "handling":
        db.update_equipment(r["equipment_id"], status="maintenance")
    return {"ok": True, "message": "已修复" if body.status == "fixed" else "已开始处理"}


# ----------------------------- 预约接口（预约在 app 库） -----------------------------
BOOKING_START_HOUR = 7
BOOKING_END_HOUR = 24
BOOKING_SLOT_MINUTES = 30


def _check_booking_window(start_s: str, end_s: str) -> None:
    """统一校验开放时段：每天 07:00-24:00，按 30 分钟块预约。

    24:00 在 datetime 中表示为次日 00:00，因此允许结束时间落在次日零点。
    """
    start = _parse_dt(start_s)
    end = _parse_dt(end_s)
    if not start or not end:
        raise HTTPException(status_code=400, detail="时间格式不正确，请重新选择时间块")
    if start.second or end.second:
        raise HTTPException(status_code=400, detail="预约时间必须为整分钟")
    if start.minute not in (0, 30) or end.minute not in (0, 30):
        raise HTTPException(status_code=400, detail="预约时间必须按 30 分钟块选择")
    if start.hour < BOOKING_START_HOUR:
        raise HTTPException(status_code=400, detail="每天可预约时间为 07:00-24:00")
    if end <= start:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    latest = datetime.combine(start.date() + timedelta(days=1), datetime.min.time())
    if end > latest:
        raise HTTPException(status_code=400, detail="每天可预约时间最晚到 24:00")
    if end.date() == start.date() and end.hour >= BOOKING_END_HOUR:
        raise HTTPException(status_code=400, detail="每天可预约时间最晚到 24:00")
    if end.date() != start.date() and not (end.date() == start.date() + timedelta(days=1) and end.hour == 0 and end.minute == 0):
        raise HTTPException(status_code=400, detail="预约不能跨天，24:00 请选择当天最后一个时间块")
    if int((end - start).total_seconds()) % (BOOKING_SLOT_MINUTES * 60) != 0:
        raise HTTPException(status_code=400, detail="预约时长必须为 30 分钟的整数倍")


@app.post("/api/reservations")
def create_reservation(body: ReservationIn, user: dict = Depends(get_current_user)):
    if user["status"] != "active":
        raise HTTPException(status_code=403, detail="账号未激活，暂不能提交预约")
    _check_booking_window(body.start_time, body.end_time)
    eq = db.get_equipment(body.equipment_id)
    if not eq:
        raise HTTPException(status_code=404, detail="设备不存在")
    if eq["status"] != "available":
        raise HTTPException(status_code=400, detail=f"设备当前状态为「{eq['status']}」，不可预约")
    conflict = db.check_conflict(body.equipment_id, body.start_time, body.end_time)
    if conflict:
        raise HTTPException(
            status_code=409,
            detail=f"时间冲突：{mask_name(conflict.get('real_name'))} 已预约 {conflict['start_time']} ~ {conflict['end_time']}",
        )
    mine = db.check_user_conflict(user["id"], body.start_time, body.end_time)
    if mine:
        raise HTTPException(
            status_code=409,
            detail=(
                f"你在此时段已有预约：{mine['equipment_name']} {mine['start_time']} ~ "
                f"{mine['end_time']}，同一时段不能同时约两台设备"
            ),
        )
    try:
        rid, code = db.create_reservation(
            user["id"], body.equipment_id, eq["name"], body.start_time, body.end_time, body.purpose
        )
    except db.ReservationConflict as e:
        row = e.row
        if e.kind == "equipment":
            raise HTTPException(
                status_code=409,
                detail=f"时间冲突：{mask_name(row.get('real_name', ''))} 已预约 {row['start_time']} ~ {row['end_time']}",
            )
        raise HTTPException(
            status_code=409,
            detail=(
                f"你在此时段已有预约：{row.get('equipment_name', '')} {row['start_time']} ~ "
                f"{row['end_time']}，同一时段不能同时约两台设备"
            ),
        )
    return {"ok": True, "id": rid, "code": code, "message": "预约已提交，等待管理员审核"}


@app.get("/api/reservations/mine")
def my_reservations(status: str = "", kw: str = "", user: dict = Depends(get_current_user)):
    return db.list_my(user["id"], status, kw)


@app.get("/api/reservations")
def list_reservations(
    status: str = "", equipment_id: int = 0, kw: str = "", admin: dict = Depends(require_admin)
):
    """管理员视图：按状态/设备/关键词(预约人/设备名/用途)模糊查询真实预约。"""
    return db.list_all(status, equipment_id, kw)


@app.post("/api/reservations/{rid}/approve")
def approve(rid: int, body: ApproveIn, admin: dict = Depends(require_admin)):
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["status"] != "pending":
        raise HTTPException(status_code=400, detail="仅待审核预约可审批")
    ok = db.set_reservation_status(
        rid, "approved", expected="pending",
        approver_id=admin["id"], approve_note=body.note, approved_at=db.now_str(),
    )
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已通过"}


@app.post("/api/reservations/{rid}/reject")
def reject(rid: int, body: ApproveIn, admin: dict = Depends(require_admin)):
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["status"] != "pending":
        raise HTTPException(status_code=400, detail="仅待审核预约可审批")
    ok = db.set_reservation_status(
        rid, "rejected", expected="pending",
        approver_id=admin["id"], approve_note=body.note, approved_at=db.now_str(),
    )
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已驳回"}


CANCEL_FREE_MINUTES = 30  # 距开始不足该分钟数后，用户取消须管理员审批


@app.post("/api/reservations/{rid}/cancel")
def cancel(rid: int, user: dict = Depends(get_current_user)):
    """取消预约。

    规则：距预约开始 30 分钟以上，用户可自助取消；进入 30 分钟窗口或已开始后，
    用户只能提交取消申请，须管理员审批；管理员可直接取消。
    """
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["user_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="无权取消该预约")
    if r["status"] in ("used", "cancelled", "rejected"):
        raise HTTPException(status_code=400, detail="该预约已结束，无法取消")
    if r["status"] == "cancel_requested":
        raise HTTPException(status_code=400, detail="该预约已提交取消申请，等待管理员审批")

    start = _parse_dt(r["start_time"])
    free_until = start - timedelta(minutes=CANCEL_FREE_MINUTES) if start else None
    self_service = user["role"] == "admin" or (free_until is not None and datetime.now() <= free_until)
    if self_service:
        ok = db.set_reservation_status(rid, "cancelled", expected=r["status"])
        msg = "已取消预约"
    else:
        ok = db.set_reservation_status(
            rid, "cancel_requested", expected=r["status"], pre_status=r["status"])
        msg = (f"距开始不足 {CANCEL_FREE_MINUTES} 分钟，已提交取消申请，请等待管理员审批")
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": msg, "self_service": self_service,
            "status": "cancelled" if self_service else "cancel_requested"}


@app.post("/api/reservations/{rid}/cancel-approve")
def cancel_approve(rid: int, admin: dict = Depends(require_admin)):
    """管理员同意取消申请。"""
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["status"] != "cancel_requested":
        raise HTTPException(status_code=400, detail="该预约没有待审批的取消申请")
    ok = db.set_reservation_status(
        rid, "cancelled", expected="cancel_requested",
        approver_id=admin["id"], approve_note="同意取消", approved_at=db.now_str())
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已同意取消"}


@app.post("/api/reservations/{rid}/cancel-reject")
def cancel_reject(rid: int, admin: dict = Depends(require_admin)):
    """管理员驳回取消申请，预约恢复原状态。"""
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["status"] != "cancel_requested":
        raise HTTPException(status_code=400, detail="该预约没有待审批的取消申请")
    back = r.get("pre_status") or "approved"
    ok = db.set_reservation_status(
        rid, back, expected="cancel_requested",
        approver_id=admin["id"], approve_note="驳回取消申请", approved_at=db.now_str())
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已驳回取消申请，预约恢复原状态"}


@app.post("/api/reservations/{rid}/complete")
def complete(rid: int, admin: dict = Depends(require_admin)):
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["status"] not in ("approved", "in_use"):
        raise HTTPException(status_code=400, detail="仅已通过/使用中的预约可标记完成")
    ok = db.set_reservation_status(rid, "used", expected_any=("approved", "in_use"))
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已标记完成"}


# ----------------------------- 设备登录（签到 / 签退） -----------------------------
def _parse_dt(value: str):
    """兼容 'YYYY-MM-DD HH:MM' / 'YYYY-MM-DD HH:MM:SS' / ISO 的本地时间解析。"""
    if not value:
        return None
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(value.strip(), f)
        except (ValueError, TypeError):
            continue
    return None


CHECKIN_EARLY_MINUTES = 30  # 允许在预约开始前多少分钟签到


@app.post("/api/reservations/{rid}/checkin")
def checkin(rid: int, user: dict = Depends(get_current_user)):
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["user_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="无权操作该预约")
    if r["status"] != "approved":
        raise HTTPException(status_code=400, detail="仅已通过预约可登录设备")

    start, end = _parse_dt(r["start_time"]), _parse_dt(r["end_time"])
    if start and end:
        now = datetime.now()
        if now < start - timedelta(minutes=CHECKIN_EARLY_MINUTES):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"还未到签到时间：可在预约开始前 {CHECKIN_EARLY_MINUTES} 分钟内签到"
                    f"（预约 {r['start_time']} ~ {r['end_time']}）"
                ),
            )
        if now >= end:
            raise HTTPException(
                status_code=400,
                detail=f"预约时段已结束（{r['end_time']}），无法签到，请重新预约",
            )

    if user["role"] != "admin":
        active = db.list_my(user["id"], "in_use")
        if active:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"你还有未结束的使用记录（{active[0]['equipment_name']} "
                    f"{active[0]['start_time']} ~ {active[0]['end_time']}），请先结束再签到"
                ),
            )

    ok = db.set_reservation_status(rid, "in_use", expected="approved", checkin_at=db.now_str())
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已登录设备，开始使用"}


@app.post("/api/reservations/{rid}/checkout")
def checkout(rid: int, user: dict = Depends(get_current_user)):
    r = db.get_reservation(rid)
    if not r:
        raise HTTPException(status_code=404, detail="预约不存在")
    if r["user_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="无权操作该预约")
    if r["status"] != "in_use":
        raise HTTPException(status_code=400, detail="仅使用中的预约可结束")
    ok = db.set_reservation_status(rid, "used", expected="in_use", checkout_at=db.now_str())
    if not ok:
        raise HTTPException(status_code=409, detail="预约状态已变化，请刷新后重新查看")
    return {"ok": True, "message": "已结束使用"}


# ----------------------------- 统计看板 -----------------------------
@app.get("/api/report")
def report(start: str = "", end: str = "", equipment_id: int = 0,
           user_type: str = "", supervisor: str = "",
           admin: dict = Depends(require_admin)):
    """预约统计：按设备、校内/校外、人员、导师、日期汇总计划与执行。"""
    return db.report_data(start=start, end=end, equipment_id=equipment_id,
                          user_type=user_type, supervisor=supervisor)

@app.get("/api/stats")
def stats(admin: dict = Depends(require_admin)):
    return {
        "total_equipment": db.count_equipment(),
        "total_users": db.count_users(),
        "total_reservations": db.count_reservations(),
        "pending_users": db.count_pending_users(),
        "pending_repairs": db.count_pending_repairs(),
        "by_status": db.res_by_status(),
        "equip_status": db.equip_by_status(),
        "top_equipment": db.top_equipment(),
        "recent": db.recent_reservations(),
        "in_use": db.list_in_use(),
    }


# ----------------------------- 兼容路由（不带 .html 的旧路径） -----------------------------
@app.get("/user", include_in_schema=False)
def _legacy_user():
    return RedirectResponse(url="/user.html", status_code=307)


@app.get("/admin", include_in_schema=False)
def _legacy_admin():
    return RedirectResponse(url="/admin.html", status_code=307)


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def _favicon():
    """内联 SVG 图标：没有图片文件也能消除 favicon 404。"""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="14" fill="#2563eb"/>'
        '<path d="M18 44V20h8a8 8 0 0 1 0 16h-8" fill="none" stroke="#fff" stroke-width="4"/>'
        '<circle cx="42" cy="20" r="4" fill="#fff"/></svg>'
    )
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


# ----------------------------- 托管前端 -----------------------------
if os.path.isdir(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    # 端口优先读环境变量 PORT（云平台/发布服务注入），本地默认 8000
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, reload=False)





