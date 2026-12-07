// 通用前端工具：鉴权、API 请求、状态映射（文案由 i18n 字典提供）
const TOKEN_KEY = "ers_token";
const USER_KEY = "ers_user";

const RES_TAG = { pending: "orange", approved: "green", in_use: "inuse", cancel_requested: "orange", rejected: "red", cancelled: "gray", used: "gray" };
const EQUIP_TAG = { available: "green", maintenance: "orange", disabled: "red" };
// 三角色账号体系：用户类型 + 账号状态（借鉴高校共享平台）
const USER_TYPE_TAG = { internal: "green", external: "inuse" };
const USER_STATUS_TAG = { active: "green", pending: "orange", rejected: "red", disabled: "gray", cancelled: "gray" };

function getToken() { return localStorage.getItem(TOKEN_KEY); }
function getUser() { try { return JSON.parse(localStorage.getItem(USER_KEY)); } catch (e) { return null; } }
function setAuth(token, user) { localStorage.setItem(TOKEN_KEY, token); localStorage.setItem(USER_KEY, JSON.stringify(user)); }
function clearAuth() { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(USER_KEY); }

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers["X-Auth-Token"] = token;
  const res = await fetch(path, Object.assign({ headers }, opts));
  const data = await res.json().catch(() => ({}));
  // 登录/注册接口的 401 是「账号密码错误」等业务提示，不能当作会话过期处理
  const isAuthEntry = /^\/api\/(admin\/login|login|register|reset-by-security|reset-password)$/.test(path);
  if (res.status === 401 && !isAuthEntry) {
    clearAuth();
    if (!location.pathname.endsWith("index.html") && location.pathname !== "/") {
      location.href = "/index.html";
    }
    throw new Error(t("err.sessionExpired"));
  }
  if (!res.ok) throw new Error(data.detail || t("err.requestFailed"));
  return data;
}

// 进入页面时校验身份；role 指定必需角色。返回 user 或跳转首页。
function requireAuth(role) {
  const user = getUser();
  const token = getToken();
  if (!user || !token) { location.href = "/index.html"; return null; }
  if (role && user.role !== role) {
    location.href = user.role === "admin" ? "/admin.html" : "/user.html";
    return null;
  }
  return user;
}

function logout() {
  api("/api/logout", { method: "POST" }).catch(() => {});
  clearAuth();
  location.href = "/index.html";
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function resTag(status) {
  return `<span class="tag ${RES_TAG[status] || "gray"}">${t("res_status." + status) || status}</span>`;
}
function equipTag(status) {
  return `<span class="tag ${EQUIP_TAG[status] || "gray"}">${t("equip_status." + status) || status}</span>`;
}
function userTypeTag(ut) {
  return `<span class="tag ${USER_TYPE_TAG[ut] || "gray"}">${t("user_type." + ut) || ut || "-"}</span>`;
}
function userStatusTag(s) {
  return `<span class="tag ${USER_STATUS_TAG[s] || "gray"}">${t("user_status." + s) || s || "-"}</span>`;
}
