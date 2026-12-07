"""邮件发送模块（账号安全：注册邮箱验证码 / 忘记密码重置码）。

支持两种真实发送通道，按优先级自动选择：
  1. Brevo HTTP API（配置 BREVO_API_KEY）：走标准 HTTPS(443)，
     适用于 Render 等封禁出站 SMTP 端口(25/465/587) 的云平台免费档。
  2. SMTP（配置 SMTP_HOST/SMTP_USER/SMTP_PASS）：本地或自建环境直接发信。
两者都未配置或发送失败时，调用方应返回 503，不得把验证码回显给用户。
只有显式设置 ERS_DEV_MODE=1 且请求来自本机时，接口才允许返回开发码用于联调。

多语言：send_code() 接受 lang（zh-CN / zh-TW / en），按语言生成邮件标题与正文；
未识别语言回退简体中文。

配置（环境变量，或 backend/.env；环境变量优先，.env 用 setdefault 加载）：
  BREVO_API_KEY  Brevo 平台 API Key（Brevo 控制台 SMTP & API → API Keys）
  BREVO_SENDER   已在 Brevo 验证的发件邮箱（不填则取 MAIL_FROM / SMTP_USER）
  SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / MAIL_FROM
"""
import os
import json
import smtplib
import secrets
import urllib.request
import urllib.error
from email.mime.text import MIMEText
from email.header import Header


def _load_dotenv() -> None:
    p = os.path.join(os.path.dirname(__file__), ".env")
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

# ----------------------------- Brevo HTTP 通道 -----------------------------
BREVO_API_KEY = (os.environ.get("BREVO_API_KEY") or "").strip()
BREVO_SENDER = (
    os.environ.get("BREVO_SENDER")
    or os.environ.get("MAIL_FROM")
    or os.environ.get("SMTP_USER")
    or ""
).strip()
BREVO_ENDPOINT = "https://api.brevo.com/v3/smtp/email"

# ----------------------------- SMTP 通道 -----------------------------
SMTP_HOST = (os.environ.get("SMTP_HOST") or "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT") or "465")
SMTP_USER = (os.environ.get("SMTP_USER") or "").strip()
SMTP_PASS = (os.environ.get("SMTP_PASS") or "").strip()
MAIL_FROM = (os.environ.get("MAIL_FROM") or SMTP_USER).strip()

_BREVO_READY = bool(BREVO_API_KEY) and bool(BREVO_SENDER)
_SMTP_READY = bool(SMTP_HOST and SMTP_USER and SMTP_PASS)

# 开发模式：仅在显式设置 ERS_DEV_MODE=1 时启用；验证码只用于本机联调，绝不回显到生产响应
DEV_MODE = not (_BREVO_READY or _SMTP_READY) and (os.environ.get("ERS_DEV_MODE", "0") == "1")

# ----------------------------- 多语言文案 -----------------------------
_LANGS = ("zh-CN", "zh-TW", "en")

_PRODUCT = {
    "zh-CN": "实验设备预约系统",
    "zh-TW": "實驗設備預約系統",
    "en": "Laboratory Equipment Reservation System",
}

_TITLES = {
    "zh-CN": {"register": "注册验证码", "reset": "重置密码验证码"},
    "zh-TW": {"register": "註冊驗證碼", "reset": "重置密碼驗證碼"},
    "en": {"register": "Registration Code", "reset": "Password Reset Code"},
}

# (问候语, 验证码引导句[含 {title} 占位], 有效期提示, 非本人提示)
_TEXT = {
    "zh-CN": (
        "您好：",
        "您正在进行【{title}】操作，验证码为：",
        "验证码 10 分钟内有效，请勿泄露给他人。",
        "如非本人操作，请忽略本邮件。",
    ),
    "zh-TW": (
        "您好：",
        "您正在進行【{title}】操作，驗證碼為：",
        "驗證碼 10 分鐘內有效，請勿洩露給他人。",
        "如非本人操作，請忽略本郵件。",
    ),
    "en": (
        "Hello,",
        "You are performing the 【{title}】 operation. Your verification code is:",
        "The code is valid for 10 minutes. Please do not share it with others.",
        "If this was not you, please ignore this email.",
    ),
}


def smtp_configured() -> bool:
    """是否具备真实发信能力（Brevo 或 SMTP 任一就绪）。"""
    return not DEV_MODE


def gen_code() -> str:
    """6 位数字验证码。"""
    return f"{secrets.randbelow(1000000):06d}"


def _norm_lang(lang: str) -> str:
    return lang if lang in _LANGS else "zh-CN"


def _build_content(purpose: str, code: str, lang: str) -> tuple:
    """返回 (标题, 纯文本正文, HTML 正文, 发件人显示名)。"""
    lang = _norm_lang(lang)
    product = _PRODUCT[lang]
    title = _TITLES[lang].get(purpose, _TITLES[lang]["register"])
    greet, code_intro, hint, ignore = _TEXT[lang]

    text_body = (
        f"{greet}\n\n"
        f"{code_intro.format(title=title)}\n"
        f"{code}\n"
        f"{hint}\n"
        f"{ignore}\n\n"
        f"— {product}"
    )
    html_body = (
        "<div style=\"font-family:Arial,'Microsoft YaHei',sans-serif;line-height:1.7;"
        "max-width:480px;margin:0 auto;padding:24px;\">"
        f"<h2 style=\"margin:0 0 12px;color:#1f2937;\">{product}</h2>"
        f"<p style=\"color:#374151;\">{code_intro.format(title=title)}</p>"
        "<p style=\"font-size:28px;font-weight:bold;letter-spacing:6px;color:#2563eb;"
        "margin:8px 0;\">"
        f"{code}</p>"
        f"<p style=\"color:#6b7280;font-size:13px;\">{hint} {ignore}</p>"
        "</div>"
    )
    return title, text_body, html_body, product


def _subject(lang: str, title: str, product: str) -> str:
    if lang == "en":
        return f"[{product}] {title}"
    return f"【{product}】{title}"


def _send_brevo(email: str, subject: str, text_body: str, html_body: str, sender_name: str) -> bool:
    """通过 Brevo HTTP API 发信（HTTPS 443，不依赖 SMTP 端口）。"""
    payload = {
        "sender": {"name": sender_name, "email": BREVO_SENDER},
        "to": [{"email": email}],
        "subject": subject,
        "textContent": text_body,
        "htmlContent": html_body,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BREVO_ENDPOINT,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "api-key": BREVO_API_KEY,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
        print(f"[mailer-brevo] 已向 {email} 发送验证码")
        return True
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")
        except Exception:
            detail = ""
        print(f"[mailer-brevo] 接口返回错误 {e.code}: {detail}")
        return False
    except Exception as e:
        print(f"[mailer-brevo] 发送失败: {e}")
        return False


def _send_smtp(email: str, subject: str, text_body: str) -> bool:
    """通过 SMTP 直接发信（本地 / 自建环境）。"""
    try:
        msg = MIMEText(text_body, "plain", "utf-8")
        msg["Subject"] = Header(subject, "utf-8")
        msg["From"] = MAIL_FROM
        msg["To"] = email
        if SMTP_PORT == 465:
            srv = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
        else:
            srv = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
            srv.starttls()
        srv.login(SMTP_USER, SMTP_PASS)
        srv.sendmail(MAIL_FROM, [email], msg.as_string())
        srv.quit()
        print(f"[mailer-smtp] 已向 {email} 发送验证码")
        return True
    except Exception as e:
        print(f"[mailer-smtp] 发送失败: {e}")
        return False


def send_code(email: str, code: str, purpose: str, lang: str = "zh-CN") -> bool:
    """发送验证码邮件；真实通道成功返回 True，开发模式/失败返回 False。

    lang 取值 zh-CN / zh-TW / en，决定邮件标题与正文语言。
    """
    lang = _norm_lang(lang)
    title, text_body, html_body, product = _build_content(purpose, code, lang)
    subject = _subject(lang, title, product)
    if DEV_MODE:
        print(f"[mailer-dev] 向 {email} 发送 {purpose} 验证码: {code}（未配置发信通道，仅开发模式）")
        return False
    if _BREVO_READY:
        if _send_brevo(email, subject, text_body, html_body, product):
            return True
        # Brevo 失败时若另有 SMTP 通道则尝试回退
        if _SMTP_READY:
            return _send_smtp(email, subject, text_body)
        return False
    return _send_smtp(email, subject, text_body)
