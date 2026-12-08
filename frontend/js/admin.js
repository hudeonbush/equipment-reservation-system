// 管理后台逻辑
function showLogin() {
  document.getElementById("adminLogin").style.display = "flex";
  document.getElementById("adminDash").style.display = "none";
}
function showDash() {
  document.getElementById("adminLogin").style.display = "none";
  document.getElementById("adminDash").style.display = "block";
}

let currentAdmin = null;
function renderWhoAdmin(me) {
  if (!me) return;
  currentAdmin = me;
  document.getElementById("who").textContent = t("admin.who", { name: me.username });
}

// 启动：有有效管理员令牌则直接进入后台，否则显示独立登录框
async function bootAdmin() {
  const token = getToken();
  if (token) {
    try {
      const me = await api("/api/me");
      if (me.role === "admin") {
        renderWhoAdmin(me);
        showDash();
        loadStats(); loadEquip(); loadReservations(); loadUsers(); loadRepairs(); loadNotices();
        return;
      }
      // 普通用户误入管理端：直接送回用户端，不展示任何管理功能
      location.href = "/user.html";
      return;
    } catch (e) { /* 令牌失效，走登录 */ }
  }
  showLogin();
}

async function adminDoLogin(e) {
  e.preventDefault();
  const msg = document.getElementById("adminLoginMsg");
  msg.className = "msg";
  try {
    const data = await api("/api/admin/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("adminUser").value.trim(),
        password: document.getElementById("adminPwd").value,
      }),
    });
    setAuth(data.token, data.user);
    msg.className = "msg ok";
    msg.textContent = t("msg.loginSuccess");
    bootAdmin();
  } catch (err) {
    msg.className = "msg err";
    msg.textContent = err.message;
  }
  return false;
}

function switchPanel(p) {
  document.querySelectorAll(".tabs .tab").forEach((tb) => tb.classList.toggle("active", tb.dataset.p === p));
  document.querySelectorAll(".panel").forEach((el) => el.classList.toggle("active", el.id === "p-" + p));
  if (p === "board") loadStats(true);
  if (p === "report") initReport();
  if (p === "approve") loadReservations();
  if (p === "users") { fillRegEntry(); loadUsers(); }
  if (p === "repairs") loadRepairs();
  if (p === "notice") loadNotices();
  if (p === "schedule") initAdminSchedule();
}

// ---------- 排期表（管理员视图：预约人完整信息） ----------
let ttWeekStart = Timetable.weekStartOf(new Date());
let ttEqLoaded = false;

async function initAdminSchedule() {
  const sel = document.getElementById("ttEquip");
  if (!ttEqLoaded) {
    const eqs = await api("/api/equipment");
    sel.innerHTML = (eqs || []).map((e) =>
      `<option value="${e.id}">${esc(e.name)}${e.status !== "available" ? "（" + t("equip_status." + e.status) + "）" : ""}</option>`).join("");
    ttEqLoaded = true;
  }
  loadAdminSchedule();
}

async function loadAdminSchedule() {
  const sel = document.getElementById("ttEquip");
  const eid = Number(sel.value || 0);
  const box = document.getElementById("adminTimetable");
  const detail = document.getElementById("ttDetail");
  if (!eid) { box.innerHTML = `<div class="tt-empty">暂无设备</div>`; return; }
  const s = Timetable.ymd(ttWeekStart) + " 00:00";
  const e = Timetable.ymd(new Date(ttWeekStart.getTime() + 7 * 86400000)) + " 00:00";
  const d = await api(`/api/equipment/${eid}/schedule?start=${encodeURIComponent(s)}&end=${encodeURIComponent(e)}`);
  const rows = d.list || [];
  document.getElementById("ttRange").textContent =
    `${Timetable.ymd(ttWeekStart)} ~ ${Timetable.ymd(new Date(ttWeekStart.getTime() + 6 * 86400000))}（${rows.length} 条）`;
  detail.innerHTML = "";
  const sum = document.getElementById("ttSummary");
  if (sum) {
    const st = { pending: "待审核", approved: "已通过", in_use: "使用中", cancel_requested: "取消申请中" };
    sum.innerHTML = rows.slice().sort((a, b) => (a.start_time > b.start_time ? 1 : -1)).slice(0, 4).map((r) =>
      `<span class="tt-sum"><b>${esc((r.start_time || "").slice(5, 16))}</b>${esc(r.user_name || "-")}<i>${esc(st[r.status] || r.status)}</i></span>`).join("");
  }
  if (!rows.length) { box.innerHTML = `<div class="tt-empty">${t("tt.none")}</div>`; return; }
  box.innerHTML = `<div class="tt-wrap" style="--tt-h:460px"><div id="ttAdminBox"></div></div>`;
  Timetable.render(document.getElementById("ttAdminBox"), rows, {
    mode: "admin",
    weekStart: ttWeekStart,
    onClick: showTTDetail,
  });
}

function showTTDetail(r) {
  const box = document.getElementById("ttDetail");
  const stTxt = t("res_status." + r.status);
  const rows = [
    [t("col.username") || "账号", r.username],
    [t("col.studentId") || "学号/工号", r.student_id],
    [t("col.department") || "院系/部门", r.department],
    [t("col.email") || "邮箱", r.email],
    [t("col.type"), r.user_type === "internal" ? t("user_type.internal") : t("user_type.external")],
    [t("col.equipment"), document.getElementById("ttEquip").selectedOptions[0].textContent],
    [t("col.start"), r.start_time],
    [t("col.end"), r.end_time],
    [t("res.code") || "预约编号", r.code],
    [t("col.purpose"), r.purpose || "-"],
  ];
  const initial = (r.user_name || "?").slice(0, 1);
  box.innerHTML = `<div class="tt-card">
    <h4><span class="tt-ava">${esc(initial)}</span>
      <span>${esc(r.user_name || "-")}<em style="font-style:normal;font-weight:400;color:var(--muted);font-size:12px;margin-left:8px">${esc(r.code || "")}</em></span>
      <span class="tag ${r.status === "pending" ? "warn" : r.status === "approved" ? "" : "muted"}">${esc(stTxt)}</span>
    </h4>
    <div class="tt-card-grid">${rows.map(([k, v]) =>
      `<div class="cell"><span class="k">${esc(k)}</span><span class="v">${esc(v == null || v === "" ? "-" : v)}</span></div>`).join("")}</div>
    <div class="tt-card-acts">
      <button class="btn" onclick="switchPanel('approve')">${t("tab.approve")}</button>
      <button class="btn ghost" onclick="document.getElementById('ttDetail').innerHTML=''">${t("btn.close")}</button>
    </div></div>`;
}

function ttShift(days) {
  ttWeekStart = days === 0
    ? Timetable.weekStartOf(new Date())
    : new Date(ttWeekStart.getTime() + days * 86400000);
  loadAdminSchedule();
}

// 统计卡片
async function loadStats(refreshBoard) {
  const s = await api("/api/stats");
  document.getElementById("stEquip").textContent = s.total_equipment;
  document.getElementById("stUsers").textContent = s.total_users;
  document.getElementById("stRes").textContent = s.total_reservations;
  document.getElementById("stPending").textContent =
    (s.by_status.pending || 0) + (s.by_status.cancel_requested || 0);
  document.getElementById("stPendingUsers").textContent = s.pending_users || 0;
  // 待处理报修角标
  const badge = document.getElementById("repairBadge");
  if (s.pending_repairs > 0) {
    badge.style.display = "inline-block";
    badge.textContent = s.pending_repairs;
  } else {
    badge.style.display = "none";
  }
  // 待审核预约角标
  const resBadge = document.getElementById("resBadge");
  if (resBadge) {
    const n = (s.by_status.pending || 0) + (s.by_status.cancel_requested || 0);
    resBadge.style.display = n > 0 ? "inline-block" : "none";
    resBadge.textContent = n;
  }
  if (refreshBoard) renderBoard(s);
}

// 设备管理
async function loadEquip() {
  const kw = document.getElementById("eqKw").value.trim();
  const status = document.getElementById("eqStatus").value;
  const list = await api(`/api/equipment?kw=${encodeURIComponent(kw)}&status=${status}`);
  const body = document.getElementById("equipBody");
  if (!list.length) { body.innerHTML = `<tr><td colspan="8" class="empty">${t("empty.equipAdmin")}</td></tr>`; return; }
  body.innerHTML = list.map((e) => `
    <tr>
      <td>${e.id}</td>
      <td><div class="eq-name-cell">${e.has_image ? `<img class="eq-thumb" src="/api/equipment/${e.id}/image?kind=device" alt="" />` : `<span class="eq-thumb ph"></span>`}${esc(tData('name', e.name))}</div></td>
      <td>${esc(tCat(e.category))}</td>
      <td>${esc(e.model)}</td>
      <td>${esc(tData('loc', e.location))}</td>
      <td>${equipTag(e.status)}</td>
      <td>${esc(tData('owner', e.manager))}</td>
      <td>
        <button class="btn sm" onclick="openEquipModal(${e.id})">${t("btn.edit")}</button>
        <button class="btn sm danger" onclick="deleteEquip(${e.id})">${t("btn.delete")}</button>
      </td>
    </tr>`).join("");
}

let eqMedia = { image: "", screen: "" };   // 本次新选的图片（dataURL）
let eqClear = { image: false, screen: false }; // 是否要求删除已有图片

function renderEqPreview(kind, url) {
  const box = document.getElementById(kind === "screen" ? "eqScreenPreview" : "eqImagePreview");
  box.innerHTML = url
    ? `<img class="thumb-lg" src="${url}" alt="" /><button class="btn sm" type="button" onclick="clearEqImage('${kind}')">${t("btn.removeImg")}</button>`
    : `<span class="hint">${t("equip.noImage")}</span>`;
}

function clearEqImage(kind) {
  eqMedia[kind] = "";
  eqClear[kind] = true;
  const file = document.getElementById(kind === "screen" ? "eqScreenFile" : "eqImageFile");
  if (file) file.value = "";
  renderEqPreview(kind, "");
}

// 图片压缩：最长边 1280/960，JPEG 质量 0.82，通常 100~300KB，便于入库
function compressImage(file, cb) {
  const reader = new FileReader();
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      const maxW = 1280, maxH = 960;
      const k = Math.min(1, maxW / Math.max(1, img.width), maxH / Math.max(1, img.height));
      const cv = document.createElement("canvas");
      cv.width = Math.round(img.width * k);
      cv.height = Math.round(img.height * k);
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      cb(cv.toDataURL("image/jpeg", 0.82));
    };
    img.onerror = () => cb("");
    img.src = reader.result;
  };
  reader.readAsDataURL(file);
}

function pickEqImage(ev, kind) {
  const f = ev.target.files && ev.target.files[0];
  if (!f) return;
  if (!/^image\//.test(f.type)) { alert(t("err.notImage")); return; }
  compressImage(f, (dataUrl) => {
    if (!dataUrl) { alert(t("err.imageRead")); return; }
    eqMedia[kind] = dataUrl;
    eqClear[kind] = false;
    renderEqPreview(kind, dataUrl);
  });
}

// 仪器档案字段：DOM id -> 接口字段名（借鉴湖南大学大型仪器共享平台的仪器信息表）
const EQ_EXTRA = [
  ["eqAssetNo", "asset_no"], ["eqSpec", "spec"], ["eqOrigin", "origin"],
  ["eqManufacturer", "manufacturer"], ["eqBelongUnit", "belong_unit"],
  ["eqPurchaseDate", "purchase_date"], ["eqOwnerPhone", "owner_phone"],
  ["eqOwnerEmail", "owner_email"], ["eqFeeInternal", "fee_internal"],
  ["eqFeeExternal", "fee_external"], ["eqFeeNote", "fee_note"],
  ["eqFeatures", "features"], ["eqNoteSample", "note_sample"],
  ["eqNoteUsage", "note_usage"], ["eqRemark", "remark"],
];

function openEquipModal(id) {
  const m = document.getElementById("eqModal");
  document.getElementById("eqMsg").className = "msg";
  if (id) {
    api(`/api/equipment`).then((list) => {
      const e = list.find((x) => x.id === id);
      if (!e) return;
      document.getElementById("eqModalTitle").textContent = t("equip.modalEdit");
      document.getElementById("eqId").value = e.id;
      document.getElementById("eqName").value = e.name;
      document.getElementById("eqCategory").value = e.category || "";
      document.getElementById("eqModel").value = e.model || "";
      document.getElementById("eqLocation").value = e.location || "";
      document.getElementById("eqState").value = e.status;
      document.getElementById("eqManager").value = e.manager || "";
      document.getElementById("eqDesc").value = e.description || "";
      document.getElementById("eqSpecs").value = e.specs || "";
      document.getElementById("eqContact").value = e.contact || "";
      EQ_EXTRA.forEach(([dom, key]) => { document.getElementById(dom).value = e[key] || ""; });
      document.getElementById("eqUseNature").value = e.use_nature || "";
      eqMedia = { image: "", screen: "" };
      eqClear = { image: false, screen: false };
      document.getElementById("eqImageFile").value = "";
      document.getElementById("eqScreenFile").value = "";
      renderEqPreview("image", e.has_image ? `/api/equipment/${e.id}/image?kind=device&t=${Date.now()}` : "");
      renderEqPreview("screen", e.has_screen ? `/api/equipment/${e.id}/image?kind=screen&t=${Date.now()}` : "");
    });
  } else {
    document.getElementById("eqModalTitle").textContent = t("equip.modalNew");
    ["eqId", "eqName", "eqCategory", "eqModel", "eqLocation", "eqManager", "eqDesc", "eqSpecs", "eqContact", ...EQ_EXTRA.map((x) => x[0])].forEach((i) => (document.getElementById(i).value = ""));
    document.getElementById("eqState").value = "available";
    document.getElementById("eqUseNature").value = "";
    eqMedia = { image: "", screen: "" };
    eqClear = { image: false, screen: false };
    document.getElementById("eqImageFile").value = "";
    document.getElementById("eqScreenFile").value = "";
    renderEqPreview("image", "");
    renderEqPreview("screen", "");
  }
  m.classList.add("show");
}
function closeEqModal() { document.getElementById("eqModal").classList.remove("show"); }

async function saveEquip() {
  const id = document.getElementById("eqId").value;
  const payload = {
    name: document.getElementById("eqName").value.trim(),
    category: document.getElementById("eqCategory").value.trim() || t("common.other"),
    model: document.getElementById("eqModel").value.trim(),
    location: document.getElementById("eqLocation").value.trim(),
    status: document.getElementById("eqState").value,
    manager: document.getElementById("eqManager").value.trim(),
    description: document.getElementById("eqDesc").value.trim(),
    specs: document.getElementById("eqSpecs").value.trim(),
    contact: document.getElementById("eqContact").value.trim(),
    use_nature: document.getElementById("eqUseNature").value,
    image_b64: eqMedia.image || "",
    screen_b64: eqMedia.screen || "",
    clear_image: !!eqClear.image,
    clear_screen: !!eqClear.screen,
  };
  EQ_EXTRA.forEach(([dom, key]) => { payload[key] = document.getElementById(dom).value.trim(); });
  const msg = document.getElementById("eqMsg");
  if (!payload.name) { msg.className = "msg err"; msg.textContent = t("err.equipNameRequired"); return; }
  try {
    if (id) {
      await api(`/api/equipment/${id}`, { method: "PUT", body: JSON.stringify(payload) });
    } else {
      await api(`/api/equipment`, { method: "POST", body: JSON.stringify(payload) });
    }
    closeEqModal();
    loadEquip(); loadStats();
  } catch (err) {
    msg.className = "msg err"; msg.textContent = err.message;
  }
}

async function deleteEquip(id) {
  if (!confirm(t("confirm.deleteEquip", { id: id }))) return;
  try {
    await api(`/api/equipment/${id}`, { method: "DELETE" });
    loadEquip(); loadStats();
  } catch (err) { alert(err.message); }
}

// 预约审批
async function loadReservations() {
  const kw = document.getElementById("resKw").value.trim();
  const status = document.getElementById("resStatus").value;
  const list = await api(`/api/reservations?kw=${encodeURIComponent(kw)}&status=${status}`);
  const body = document.getElementById("resBody");
  if (!list.length) { body.innerHTML = `<tr><td colspan="8" class="empty">${t("empty.reservations")}</td></tr>`; return; }
  body.innerHTML = list.map((r) => {
    let acts = "-";
    if (r.status === "pending") {
      acts = `<button class="btn sm primary" onclick="approve(${r.id})">${t("btn.approve")}</button>
              <button class="btn sm danger" onclick="openRejModal(${r.id})">${t("btn.reject")}</button>`;
    } else if (r.status === "approved") {
      acts = `<button class="btn sm" onclick="checkin(${r.id})">${t("btn.checkin")}</button>
              <button class="btn sm" onclick="complete(${r.id})">${t("btn.complete")}</button>
              <button class="btn sm danger" onclick="cancel(${r.id})">${t("btn.cancel")}</button>`;
    } else if (r.status === "in_use") {
      acts = `<button class="btn sm primary" onclick="checkout(${r.id})">${t("btn.checkout")}</button>
              <button class="btn sm danger" onclick="cancel(${r.id})">${t("btn.cancel")}</button>`;
    } else if (r.status === "cancel_requested") {
      acts = `<button class="btn sm primary" onclick="cancelApprove(${r.id})">${t("btn.approveCancel")}</button>
              <button class="btn sm danger" onclick="cancelReject(${r.id})">${t("btn.rejectCancel")}</button>`;
    }
    return `<tr>
      <td>${esc(r.code || r.id)}</td>
      <td>${esc(tData('name', r.equipment_name))}</td>
      <td>${esc(r.user_name)}</td>
      <td>${userTypeTag(r.user_type)}</td>
      <td class="rtime"><span>${esc(r.start_time)}</span><span>${esc(r.end_time)}</span></td>
      <td>${esc(r.purpose)}</td>
      <td>${resTag(r.status)}</td>
      <td>${acts}</td>
    </tr>`;
  }).join("");
}

// 账号管理
function regUrlValue() {
  return location.origin + "/index.html";
}

async function fillRegEntry() {
  const el = document.getElementById("regUrl");
  if (el) el.value = regUrlValue();
  try {
    const s = await api("/api/stats");
    const c = document.getElementById("regUserCount");
    if (c) c.textContent = t("admin.regCount", { n: s.total_users || 0 });
  } catch (e) { /* 统计失败不影响入口 */ }
}

function copyRegUrl() {
  const url = regUrlValue();
  const input = document.getElementById("regUrl");
  const btn = document.querySelector(".reg-entry .btn.sm:not(.primary)");
  const done = () => {
    if (!btn) return;
    const old = btn.textContent;
    btn.textContent = t("admin.regCopied");
    setTimeout(() => { btn.textContent = old; }, 1600);
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(url).then(done, () => {
      if (input) { input.select(); document.execCommand("copy"); done(); }
    });
  } else if (input) {
    input.select();
    document.execCommand("copy");
    done();
  }
}

function openRegPage() {
  window.open(regUrlValue(), "_blank");
}

async function loadUsers() {
  const kw = document.getElementById("uKw").value.trim();
  const ut = document.getElementById("uType").value;
  const st = document.getElementById("uStatus").value;
  const list = await api(`/api/users?kw=${encodeURIComponent(kw)}&user_type=${ut}&status=${st}`);
  const body = document.getElementById("userBody");
  if (!list.length) { body.innerHTML = `<tr><td colspan="9" class="empty">${t("empty.users")}</td></tr>`; return; }
  body.innerHTML = list.map((u) => {
    const org = u.user_type === "external"
      ? `${esc(u.org_name || "-")}${u.org_type ? "（" + esc(u.org_type) + "）" : ""}`
      : esc(u.department || "-");
    const idinfo = u.user_type === "external"
      ? `${t("label.supervisor")}${esc(u.supervisor || "-")}`
      : `${t("label.studentId")}${esc(u.student_id || "-")}${u.supervisor ? " · " + t("label.supervisor") + esc(u.supervisor) : ""}`;
    let acts = "-";
    if (u.status === "pending") {
      acts = `<button class="btn sm primary" onclick="approveUser(${u.id})">${t("btn.activate")}</button>
              <button class="btn sm danger" onclick="rejectUser(${u.id})">${t("btn.reject")}</button>`;
    } else if (u.status === "cancelled") {
      acts = `<button class="btn sm" onclick="openPwdModal(${u.id}, '${esc(u.real_name || u.username)}')">${t("btn.resetPwd")}</button>`;
    } else {
      const toggle = u.status === "disabled"
        ? `<button class="btn sm" onclick="toggleUser(${u.id})">${t("btn.enable")}</button>`
        : `<button class="btn sm danger" onclick="toggleUser(${u.id})">${t("btn.disable")}</button>`;
      acts = `${toggle}<button class="btn sm" onclick="openPwdModal(${u.id}, '${esc(u.real_name || u.username)}')">${t("btn.resetPwd")}</button>
              <button class="btn sm danger" onclick="cancelUserAccount(${u.id})">${t("btn.cancelAccount")}</button>`;
    }
    return `<tr>
      <td>${u.id}</td>
      <td>${esc(u.username)}</td>
      <td>${esc(u.real_name || "-")}</td>
      <td>${userTypeTag(u.user_type)}</td>
      <td>${org}</td>
      <td>${idinfo}</td>
      <td>${userStatusTag(u.status)}</td>
      <td>${esc(u.created_at || "-")}</td>
      <td>${acts}</td>
    </tr>`;
  }).join("");
}

async function approveUser(id) {
  try {
    const r = await api(`/api/users/${id}/approve`, { method: "POST" });
    alert(r.message); loadUsers(); loadStats();
  } catch (err) { alert(err.message); }
}
async function rejectUser(id) {
  if (!confirm(t("confirm.rejectUser"))) return;
  try {
    await api(`/api/users/${id}/reject`, { method: "POST" });
    loadUsers(); loadStats();
  } catch (err) { alert(err.message); }
}
async function toggleUser(id) {
  try {
    const r = await api(`/api/users/${id}/toggle`, { method: "POST" });
    alert(r.message); loadUsers(); loadStats();
  } catch (err) { alert(err.message); }
}
async function cancelUserAccount(id) {
  if (!confirm(t("confirm.cancelUser"))) return;
  try {
    const r = await api(`/api/users/${id}/cancel-account`, { method: "POST" });
    alert(r.message); loadUsers(); loadStats();
  } catch (err) { alert(err.message); }
}
function openPwdModal(id, name) {
  document.getElementById("pwdUid").value = id;
  document.getElementById("pwdUserName").textContent = name;
  document.getElementById("pwdNew").value = "";
  document.getElementById("pwdModal").classList.add("show");
}
function closePwdModal() { document.getElementById("pwdModal").classList.remove("show"); }
async function confirmResetPwd() {
  const id = document.getElementById("pwdUid").value;
  const np = document.getElementById("pwdNew").value;
  if (np.length < 6) { alert(t("err.pwdMin6")); return; }
  try {
    const r = await api(`/api/users/${id}/reset-password`, { method: "POST", body: JSON.stringify({ new_password: np }) });
    alert(r.message); closePwdModal();
  } catch (err) { alert(err.message); }
}

async function approve(id) {
  try { await api(`/api/reservations/${id}/approve`, { method: "POST", body: JSON.stringify({ note: "" }) }); loadReservations(); loadStats(); }
  catch (err) { alert(err.message); }
}
function openRejModal(id) {
  document.getElementById("rejRid").value = id;
  document.getElementById("rejId").textContent = id;
  document.getElementById("rejNote").value = "";
  document.getElementById("rejModal").classList.add("show");
}
function closeRejModal() { document.getElementById("rejModal").classList.remove("show"); }
async function confirmReject() {
  const id = document.getElementById("rejRid").value;
  try {
    await api(`/api/reservations/${id}/reject`, { method: "POST", body: JSON.stringify({ note: document.getElementById("rejNote").value.trim() }) });
    closeRejModal(); loadReservations(); loadStats();
  } catch (err) { alert(err.message); }
}
async function complete(id) {
  try { await api(`/api/reservations/${id}/complete`, { method: "POST" }); loadReservations(); loadStats(); }
  catch (err) { alert(err.message); }
}
async function cancel(id) {
  if (!confirm(t("confirm.cancelRes"))) return;
  try { await api(`/api/reservations/${id}/cancel`, { method: "POST" }); loadReservations(); loadStats(); }
  catch (err) { alert(err.message); }
}
async function cancelApprove(id) {
  try {
    const r = await api(`/api/reservations/${id}/cancel-approve`, { method: "POST" });
    alert(r.message); loadReservations(); loadStats();
  } catch (err) { alert(err.message); }
}
async function cancelReject(id) {
  try {
    const r = await api(`/api/reservations/${id}/cancel-reject`, { method: "POST" });
    alert(r.message); loadReservations(); loadStats();
  } catch (err) { alert(err.message); }
}
async function checkin(id) {
  if (!confirm(t("confirm.checkin"))) return;
  try { await api(`/api/reservations/${id}/checkin`, { method: "POST" }); loadReservations(); loadStats(); }
  catch (err) { alert(err.message); }
}
async function checkout(id) {
  if (!confirm(t("confirm.checkout"))) return;
  try { await api(`/api/reservations/${id}/checkout`, { method: "POST" }); loadReservations(); loadStats(); }
  catch (err) { alert(err.message); }
}

// 设备报修
function repairTag(s) {
  const cls = { pending: "warn", handling: "info", fixed: "ok", closed: "muted" }[s] || "muted";
  return `<span class="tag ${cls}">${t("repair_status." + s) || s}</span>`;
}

async function loadRepairs() {
  const status = document.getElementById("rpStatus").value;
  const r = await api(`/api/repairs?status=${status}`);
  const body = document.getElementById("repairAdminBody");
  const list = r.list || [];
  window._repairList = list; // 供处理弹窗读取设备名
  if (!list.length) { body.innerHTML = `<tr><td colspan="7" class="empty">${t("empty.repairs")}</td></tr>`; return; }
  body.innerHTML = list.map((x) => {
    let acts = "-";
    if (x.status === "pending" || x.status === "handling") {
      acts = `<button class="btn sm primary" onclick="openRpHandleModal(${x.id})">${t("btn.handle")}</button>`;
    }
    return `<tr>
      <td>${x.id}</td>
      <td>${esc(tData('name', x.equipment_name))}</td>
      <td>${esc(x.user_name || "-")}</td>
      <td>${esc(x.issue)}</td>
      <td>${repairTag(x.status)}</td>
      <td>${esc(x.created_at)}</td>
      <td>${acts}</td>
    </tr>`;
  }).join("");
}

function openRpHandleModal(id) {
  const list = (window._repairList || []);
  const x = list.find((r) => r.id === id);
  document.getElementById("rpHandleRid").value = id;
  document.getElementById("rpHandleId").textContent = id;
  document.getElementById("rpHandleEq").textContent = x ? tData('name', x.equipment_name) : "";
  document.getElementById("rpHandleNote").value = "";
  document.getElementById("rpMsg").className = "msg";
  document.getElementById("rpHandleModal").classList.add("show");
}
function closeRpHandleModal() { document.getElementById("rpHandleModal").classList.remove("show"); }

async function submitRpHandle(st) {
  const rid = document.getElementById("rpHandleRid").value;
  const msg = document.getElementById("rpMsg");
  try {
    const r = await api(`/api/repairs/${rid}/handle`, {
      method: "PUT",
      body: JSON.stringify({ status: st, note: document.getElementById("rpHandleNote").value.trim() }),
    });
    closeRpHandleModal();
    alert(r.message);
    loadRepairs(); loadStats();
  } catch (err) {
    msg.className = "msg err"; msg.textContent = err.message;
  }
}

// 通知公告
async function loadNotices() {
  // 管理员看全部（含停用）：先拉全部公告
  const r = await api(`/api/announcements`);
  const all = r.list || [];
  window._allNotices = all;
  const body = document.getElementById("noticeBody");
  if (!all.length) { body.innerHTML = `<tr><td colspan="6" class="empty">${t("empty.notice")}</td></tr>`; return; }
  body.innerHTML = all.map((a) => `<tr>
    <td>${a.id}</td>
    <td>${esc(a.title)}</td>
    <td>${esc(a.content || "-")}</td>
    <td>${a.active ? `<span class="tag ok">${t("notice.on")}</span>` : `<span class="tag muted">${t("notice.off")}</span>`}</td>
    <td>${esc(a.created_at)}</td>
    <td>
      <button class="btn sm" onclick="toggleNotice(${a.id})">${a.active ? t("btn.disableNotice") : t("btn.enableNotice")}</button>
      <button class="btn sm danger" onclick="deleteNotice(${a.id})">${t("btn.delete")}</button>
    </td>
  </tr>`).join("");
}

function openNoticeModal() {
  document.getElementById("ntTitle").value = "";
  document.getElementById("ntContent").value = "";
  document.getElementById("ntMsg").className = "msg";
  document.getElementById("noticeModal").classList.add("show");
}
function closeNoticeModal() { document.getElementById("noticeModal").classList.remove("show"); }

async function saveNotice() {
  const title = document.getElementById("ntTitle").value.trim();
  const msg = document.getElementById("ntMsg");
  if (!title) { msg.className = "msg err"; msg.textContent = t("err.noticeTitle"); return; }
  try {
    await api("/api/announcements", {
      method: "POST",
      body: JSON.stringify({ title, content: document.getElementById("ntContent").value.trim() }),
    });
    closeNoticeModal();
    loadNotices();
  } catch (err) {
    msg.className = "msg err"; msg.textContent = err.message;
  }
}

async function toggleNotice(id) {
  try {
    await api(`/api/announcements/${id}/toggle`, { method: "PUT" });
    loadNotices();
  } catch (err) { alert(err.message); }
}
async function deleteNotice(id) {
  if (!confirm(t("confirm.deleteNotice", { id: id }))) return;
  try {
    await api(`/api/announcements/${id}`, { method: "DELETE" });
    loadNotices();
  } catch (err) { alert(err.message); }
}

// 数据看板
function renderBoard(s) {
  const maxTop = Math.max(1, ...s.top_equipment.map((x) => x.c));
  document.getElementById("topEquip").innerHTML = s.top_equipment.length
    ? s.top_equipment.map((x) => `
      <div class="bar-row"><div class="name" title="${esc(tData('name', x.name))}">${esc(tData('name', x.name))}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${(x.c / maxTop) * 100}%"></div></div>
      <div class="num">${x.c}</div></div>`).join("")
    : `<div class="empty">${t("empty.board")}</div>`;

  const order = ["pending", "cancel_requested", "approved", "in_use", "rejected", "cancelled", "used"];
  const maxS = Math.max(1, ...order.map((k) => s.by_status[k] || 0));
  document.getElementById("statusDist").innerHTML = order.map((k) => {
    const c = s.by_status[k] || 0;
    return `<div class="bar-row"><div class="name">${t("res_status." + k)}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${(c / maxS) * 100}%"></div></div>
      <div class="num">${c}</div></div>`;
  }).join("");

  const eqOrder = ["available", "maintenance", "disabled"];
  const maxE = Math.max(1, ...eqOrder.map((k) => s.equip_status[k] || 0));
  document.getElementById("equipDist").innerHTML = eqOrder.map((k) => {
    const c = s.equip_status[k] || 0;
    return `<div class="bar-row"><div class="name">${t("equip_status." + k)}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${(c / maxE) * 100}%"></div></div>
      <div class="num">${c}</div></div>`;
  }).join("");

  const rb = document.getElementById("recentBody");
  if (!s.recent.length) { rb.innerHTML = `<tr><td colspan="5" class="empty">${t("empty.reservations")}</td></tr>`; return; }
  rb.innerHTML = s.recent.map((r) => `<tr>
    <td>${esc(tData('name', r.equipment_name))}</td><td>${esc(r.user_name)}</td>
    <td>${userTypeTag(r.user_type)}</td>
    <td>${esc(r.start_time)} ~ ${esc(r.end_time)}</td><td>${resTag(r.status)}</td></tr>`).join("");

  const ib = document.getElementById("inUseBody");
  if (!s.in_use.length) { ib.innerHTML = `<tr><td colspan="5" class="empty">${t("empty.inUse")}</td></tr>`; return; }
  ib.innerHTML = s.in_use.map((r) => `<tr>
    <td>${esc(tData('name', r.equipment_name))}</td><td>${esc(r.user_name)}</td>
    <td>${userTypeTag(r.user_type)}</td>
    <td>${esc(r.checkin_at || "-")}</td>
    <td>${esc(r.start_time)} ~ ${esc(r.end_time)}</td></tr>`).join("");
}

// ---------- 统计分析 ----------
let reportReady = false;

function reportYmd(d) {
  const pad = (n) => (n < 10 ? "0" : "") + n;
  return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
}

function setDefaultReportDates() {
  const now = new Date();
  const first = new Date(now.getFullYear(), now.getMonth(), 1);
  const later = new Date(now.getTime() + 30 * 86400000);
  const start = document.getElementById("rpStart");
  const end = document.getElementById("rpEnd");
  if (start && !start.value) start.value = reportYmd(first);
  if (end && !end.value) end.value = reportYmd(later);
}

async function initReport() {
  setDefaultReportDates();
  const sel = document.getElementById("rpEquip");
  if (!reportReady) {
    try {
      const eqs = await api("/api/equipment");
      const keep = sel.value;
      sel.innerHTML = `<option value="">${t("report.allEquip")}</option>` +
        (eqs || []).map((e) => `<option value="${e.id}">${esc(tData("name", e.name))}</option>`).join("");
      sel.value = keep;
    } catch (e) { /* 设备列表失败不阻塞统计 */ }
    reportReady = true;
  }
  loadReport();
}

async function loadReport() {
  setDefaultReportDates();
  const qs = new URLSearchParams({
    start: document.getElementById("rpStart").value || "",
    end: document.getElementById("rpEnd").value || "",
    equipment_id: document.getElementById("rpEquip").value || "0",
    user_type: document.getElementById("rpType").value || "",
    supervisor: document.getElementById("rpSupervisor").value.trim(),
  });
  try {
    const d = await api("/api/report?" + qs.toString());
    renderReport(d);
  } catch (e) {
    const box = document.getElementById("reportSummary");
    if (box) box.innerHTML = `<div class="empty" style="grid-column:1/-1">${t("err.requestFailed")}</div>`;
  }
}

function resetReport() {
  document.getElementById("rpStart").value = "";
  document.getElementById("rpEnd").value = "";
  document.getElementById("rpEquip").value = "";
  document.getElementById("rpType").value = "";
  document.getElementById("rpSupervisor").value = "";
  setDefaultReportDates();
  loadReport();
}

function reportTypeLabel(k) {
  if (k === "internal" || k === "external") {
    const v = t("user_type." + k);
    if (v && v !== "user_type." + k) return v;
  }
  return k === "internal" ? "校内" : k === "external" ? "校外" : (k || "-");
}

function reportTable(rows, labelFn) {
  if (!rows || !rows.length) {
    return `<tr><td colspan="6" class="empty">${t("report.empty")}</td></tr>`;
  }
  return rows.map((r) => `<tr>
    <td>${esc(labelFn ? labelFn(r) : r.label)}</td>
    <td>${r.planned || 0}</td>
    <td>${r.executed || 0}</td>
    <td>${(r.rate || 0).toFixed(1)}%</td>
    <td>${(r.planned_hours || 0).toFixed(1)}</td>
    <td>${(r.executed_hours || 0).toFixed(1)}</td>
  </tr>`).join("");
}

function renderReport(d) {
  const s = d.summary || {};
  document.getElementById("reportSummary").innerHTML = [
    [t("report.planned"), s.planned || 0, t("report.countUnit")],
    [t("report.executed"), s.executed || 0, t("report.countUnit")],
    [t("report.rate"), (s.rate || 0).toFixed(1) + "%", ""],
    [t("report.people"), s.people || 0, t("report.personUnit")],
    [t("report.hours"), (s.executed_hours || 0).toFixed(1), t("report.hourUnit")],
  ].map(([k, v, sub]) => `<div class="card"><div class="k">${esc(k)}</div><div class="v">${esc(String(v))}</div>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>`).join("");

  document.getElementById("reportEquipBody").innerHTML = reportTable(d.by_equipment);
  document.getElementById("reportTypeBody").innerHTML = reportTable(d.by_user_type, (r) => reportTypeLabel(r.key));
  document.getElementById("reportUserBody").innerHTML = reportTable(d.by_user);
  document.getElementById("reportSupervisorBody").innerHTML = reportTable(d.by_supervisor);
  document.getElementById("reportDateBody").innerHTML = reportTable(d.by_date);
}

// 语言切换后重刷全部面板，避免残留旧语言
function refreshAfterLang() {
  if (document.getElementById("adminDash").style.display === "none") return;
  renderWhoAdmin(currentAdmin);
  loadStats();
  loadEquip(); loadReservations(); loadUsers(); loadRepairs(); loadNotices();
}
window.addEventListener("ers:langchange", refreshAfterLang);

// 初始化
bootAdmin();
