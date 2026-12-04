// 预约人门户逻辑
let user = requireAuth("user");
let favIds = new Set(); // 收藏的设备 id 集合

function renderWho() {
  if (!user) return;
  const typeName = user.user_type ? (t("user_type." + user.user_type) || "") : "";
  document.getElementById("who").textContent = t("who.wrap", { name: user.real_name || user.username, type: typeName });
}

if (user) {
  if (user.role === "admin") { location.href = "/admin.html"; }
  else { renderWho(); }
}

function switchPanel(p) {
  document.querySelectorAll(".tabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.p === p));
  document.querySelectorAll(".panel").forEach((el) => el.classList.toggle("active", el.id === "p-" + p));
  if (p === "mine") loadMine();
  if (p === "favorites") loadFavorites();
  if (p === "repairs") loadMyRepairs();
}

// 通知公告
async function loadAnnouncements() {
  try {
    const r = await api("/api/announcements");
    const list = (r.list || []).filter((a) => a.active);
    const box = document.getElementById("announceBox");
    if (!list.length) { box.style.display = "none"; return; }
    box.innerHTML = list.map((a) =>
      `<div class="announce-item"><b>📢 ${esc(a.title)}</b><span>${esc(a.content || "")}</span></div>`).join("");
    box.style.display = "block";
  } catch (e) { /* 无公告不展示 */ }
}

// 设备分类筛选
async function loadCats() {
  try {
    const r = await api("/api/equipment-categories");
    const sel = document.getElementById("bCat");
    sel.innerHTML = `<option value="">${t("filter.allCat")}</option>` +
      (r.categories || []).map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  } catch (e) { /* 分类加载失败不阻塞 */ }
}

// 收藏状态
async function loadFavIds() {
  try {
    const r = await api("/api/favorites");
    favIds = new Set(r.ids || []);
  } catch (e) { favIds = new Set(); }
}

async function toggleFav(eid, ev) {
  if (ev) { ev.stopPropagation(); ev.preventDefault(); }
  try {
    if (favIds.has(eid)) {
      await api(`/api/favorites/${eid}`, { method: "DELETE" });
      favIds.delete(eid);
    } else {
      await api(`/api/favorites/${eid}`, { method: "POST" });
      favIds.add(eid);
    }
    // 刷新当前可见列表
    if (document.getElementById("p-browse").classList.contains("active")) loadEquip();
    else loadFavorites();
  } catch (err) { alert(err.message); }
}

function favBtn(eid) {
  const on = favIds.has(eid);
  return `<button class="fav ${on ? "on" : ""}" title="${on ? t("fav.titleOn") : t("fav.titleOff")}" onclick="toggleFav(${eid}, event)">${on ? "♥" : "♡"}</button>`;
}

function renderEquipTable(list, bodyId, emptyText) {
  const body = document.getElementById(bodyId);
  if (!list.length) { body.innerHTML = `<tr><td colspan="9" class="empty">${emptyText}</td></tr>`; return; }
  body.innerHTML = list.map((e) => {
    const canBook = e.status === "available";
    const btn = canBook
      ? `<button class="btn sm primary" onclick="openResModal(${e.id}, '${esc(tData('name', e.name))}')">${t("btn.book")}</button>`
      : `<span class="tag ${EQUIP_TAG[e.status]}">${t("equip_status." + e.status)}</span>`;
    return `<tr>
      <td data-label="${t("col.fav")}">${favBtn(e.id)}</td>
      <td data-label="${t("col.name")}"><div class="eq-name-cell">${e.has_image ? `<img class="eq-thumb" src="/api/equipment/${e.id}/image?kind=device" alt="" />` : `<span class="eq-thumb ph"></span>`}<a href="javascript:void(0)" onclick="openEquipDetail(${e.id})">${esc(tData('name', e.name))}</a></div></td>
      <td data-label="${t("col.category")}">${esc(tCat(e.category))}</td>
      <td data-label="${t("col.model")}">${esc(e.model)}</td>
      <td data-label="${t("col.location")}">${esc(tData('loc', e.location))}</td>
      <td data-label="${t("col.status")}">${equipTag(e.status)}</td>
      <td data-label="${t("col.manager")}">${esc(tData('owner', e.manager))}</td>
      <td data-label="${t("col.desc")}">${esc(tData('desc', e.description))}</td>
      <td data-label="${t("col.acts")}">${btn}</td>
    </tr>`;
  }).join("");
}

// 设备详情：仪器信息 / 预约资源 / 同类仪器（借鉴湖南大学大型仪器共享平台的详情页分区）
let curDetail = null; // 当前查看的设备（供报修）

function switchDetailTab(name) {
  document.querySelectorAll("#detailTabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll("#detailModal .tab-pane").forEach((p) => p.classList.toggle("active", p.id === "pane-" + name));
}

async function openEquipDetail(id) {
  const d = await api(`/api/equipment/${id}`);
  curDetail = d;
  document.getElementById("detailName").textContent = tData('name', d.name);
  const media = document.getElementById("detailMedia");
  media.style.display = (d.has_image || d.has_screen) ? "grid" : "none";
  media.innerHTML = `
    ${d.has_image ? `<figure><img src="/api/equipment/${d.id}/image?kind=device&t=${Date.now()}" alt=""><figcaption>${t("detail.deviceImage")}</figcaption></figure>` : ""}
    ${d.has_screen ? `<figure><img src="/api/equipment/${d.id}/image?kind=screen&t=${Date.now()}" alt=""><figcaption>${t("detail.screenImage")}</figcaption></figure>` : ""}`;

  // 使用统计条（使用者 / 预约次数 / 总机时 / 收藏）
  const st = d.stats || { users: 0, books: 0, hours: 0, favs: 0 };
  document.getElementById("detailStats").innerHTML = [
    ["detail.statsUsers", st.users],
    ["detail.statsBooks", st.books],
    ["detail.statsHours", st.hours],
    ["detail.statsFavs", st.favs],
  ].map(([k, v]) => `<div class="stat"><span class="stat-n">${v}</span><span class="stat-l">${t(k)}</span></div>`).join("");

  // 收费标准卡片
  const fee = document.getElementById("detailFee");
  if (d.fee_internal || d.fee_external || d.fee_note) {
    fee.style.display = "block";
    fee.innerHTML = `<div class="fee-title">${t("detail.fee")}</div>
      ${d.fee_internal ? `<div class="fee-row"><span>${t("detail.feeInternal")}</span><b>${esc(d.fee_internal)}</b></div>` : ""}
      ${d.fee_external ? `<div class="fee-row"><span>${t("detail.feeExternal")}</span><b>${esc(d.fee_external)}</b></div>` : ""}
      ${d.fee_note ? `<div class="fee-note">${esc(d.fee_note)}</div>` : ""}`;
  } else {
    fee.style.display = "none";
    fee.innerHTML = "";
  }

  // 仪器档案（逐项展示，空值跳过）
  const items = [
    ["equip.assetNo", d.asset_no], ["equip.spec", d.spec], ["col.model", d.model],
    ["equip.origin", d.origin], ["equip.manufacturer", d.manufacturer],
    ["equip.belongUnit", d.belong_unit], ["equip.useNature", d.use_nature],
    ["equip.purchaseDate", d.purchase_date], ["col.category", tCat(d.category)],
    ["col.location", tData('loc', d.location)], ["col.manager", tData('owner', d.manager)],
    ["equip.ownerPhone", d.owner_phone], ["equip.ownerEmail", d.owner_email],
  ].filter(([, v]) => v);
  document.getElementById("detailInfo").innerHTML = `
    <div class="d-item"><span class="d-k">${t("col.status")}</span><span class="d-v">${equipTag(d.status)}</span></div>
    ${items.map(([k, v]) => `<div class="d-item"><span class="d-k">${t(k)}</span><span class="d-v">${esc(v)}</span></div>`).join("")}
    ${d.description ? `<div class="d-item full"><span class="d-k">${t("col.desc")}</span><span class="d-v">${esc(tData('desc', d.description))}</span></div>` : ""}
    ${d.contact ? `<div class="d-item full"><span class="d-k">${t("detail.contact")}</span><span class="d-v">${esc(d.contact)}</span></div>` : ""}`;

  // 技术资料分区
  const docs = [
    ["detail.specs", d.specs],
    ["detail.features", d.features],
    ["detail.noteSample", d.note_sample],
    ["detail.noteUsage", d.note_usage],
    ["detail.remark", d.remark],
  ].filter(([, v]) => v);
  document.getElementById("detailDocs").innerHTML = docs.map(([k, v]) => `
    <div class="doc-sec">
      <div class="doc-title">${t(k)}</div>
      <div class="doc-body">${esc(v).replace(/\n/g, "<br>")}</div>
    </div>`).join("");

  // 预约资源：排期时间表 + 使用记录
  const sch = document.getElementById("detailSchedule");
  let ttRows = [];
  try {
    const sd = await api(`/api/equipment/${id}/schedule`);
    ttRows = sd.list || [];
  } catch (e) {
    ttRows = d.schedule || [];
  }
  if (!ttRows.length) {
    sch.innerHTML = `<div class="empty">${t("empty.noSchedule")}</div>`;
  } else {
    sch.innerHTML = `<div id="ttDetailBox" class="tt-wrap" style="--tt-h:360px"></div>`;
    Timetable.render(document.getElementById("ttDetailBox"), ttRows, { mode: "user" });
  }
  const hist = document.getElementById("detailHistory");
  hist.innerHTML = d.usage_history.length
    ? d.usage_history.map((r) => `
      <div class="s-row">
        <span class="s-time">${esc(r.start_time)} ~ ${esc(r.end_time)}</span>
        <span>${esc(r.user_name)}</span>${userTypeTag(r.user_type)}${resTag(r.status)}
      </div>`).join("")
    : `<div class="empty">${t("empty.noHistory")}</div>`;

  // 同类仪器
  const sim = document.getElementById("detailSimilar");
  sim.innerHTML = (d.similar && d.similar.length)
    ? `<div class="sim-list">${d.similar.map((e) => `
        <div class="sim-item">
          ${e.has_image ? `<img class="sim-thumb" src="/api/equipment/${e.id}/image?kind=device&t=${Date.now()}" alt="">` : `<span class="eq-thumb ph"></span>`}
          <div class="sim-meta">
            <a href="javascript:void(0)" onclick="openEquipDetail(${e.id})">${esc(tData('name', e.name))}</a>
            <span class="mini-hint">${esc(tCat(e.category))} · ${esc(e.model || "-")} · ${esc(tData('loc', e.location) || "-")}</span>
          </div>
          <span class="tag ${EQUIP_TAG[e.status]}">${t("equip_status." + e.status)}</span>
        </div>`).join("")}</div>`
    : `<div class="empty">${t("detail.noSimilar")}</div>`;

  switchDetailTab("info");
  document.getElementById("detailModal").classList.add("show");
}
function closeDetailModal() { document.getElementById("detailModal").classList.remove("show"); }

// 设备排期加载（预约冲突可视化：时间表，姓名脱敏）
async function loadSchedule(eid) {
  const box = document.getElementById("scheduleList");
  const hint = document.getElementById("scheduleHint");
  box.innerHTML = `<div class="empty">${t("schedule.loading")}</div>`;
  try {
    const d = await api(`/api/equipment/${eid}/schedule`);
    const rows = d.list || [];
    hint.textContent = t("schedule.hint", { n: rows.length });
    if (!rows.length) {
      box.innerHTML = `<div class="empty">${t("schedule.free")}</div>`;
      return;
    }
    box.innerHTML = `<div id="ttResBox" class="tt-wrap" style="--tt-h:320px"></div>`;
    Timetable.render(document.getElementById("ttResBox"), rows, { mode: "user" });
  } catch (err) {
    box.innerHTML = `<div class="empty">${t("schedule.fail")}</div>`;
  }
}

// 设备查询
async function loadEquip() {
  const kw = document.getElementById("bKw").value.trim();
  const status = document.getElementById("bStatus").value;
  const category = document.getElementById("bCat").value;
  const list = await api(`/api/equipment?kw=${encodeURIComponent(kw)}&status=${status}&category=${encodeURIComponent(category)}`);
  renderEquipTable(list, "browseBody", t("empty.equipment"));
}

// 我的收藏
async function loadFavorites() {
  const list = await api(`/api/equipment`);
  const favs = list.filter((e) => favIds.has(e.id));
  renderEquipTable(favs, "favBody", t("empty.favorites"));
}

// 预约弹窗
function openResModal(id, name) {
  document.getElementById("resEqId").value = id;
  document.getElementById("resEqName").textContent = name;
  document.getElementById("resMsg").className = "msg";
  document.getElementById("resStart").value = "";
  document.getElementById("resEnd").value = "";
  document.getElementById("resPurpose").value = "";
  document.getElementById("resModal").classList.add("show");
  loadSchedule(id); // 打开即显示设备排期
}
function closeResModal() { document.getElementById("resModal").classList.remove("show"); }

function fmt(dt) { return dt.replace("T", " "); } // datetime-local -> 'YYYY-MM-DD HH:MM'

async function submitRes() {
  const payload = {
    equipment_id: parseInt(document.getElementById("resEqId").value, 10),
    start_time: fmt(document.getElementById("resStart").value),
    end_time: fmt(document.getElementById("resEnd").value),
    purpose: document.getElementById("resPurpose").value.trim(),
  };
  const msg = document.getElementById("resMsg");
  if (!payload.start_time || !payload.end_time) { msg.className = "msg err"; msg.textContent = t("err.timeRequired"); return; }
  try {
    const r = await api("/api/reservations", { method: "POST", body: JSON.stringify(payload) });
    closeResModal();
    alert(r.message);
    switchPanel("mine");
    loadEquip();
  } catch (err) {
    msg.className = "msg err"; msg.textContent = err.message;
  }
}

// 我的预约（分类视图）
let mineCat = ""; // '' 全部 | active 进行中 | history 历史

function pickMineCat(v) {
  mineCat = v;
  document.querySelectorAll(".sub-tabs .sub-tab").forEach((tb) =>
    tb.classList.toggle("active", tb.dataset.v === v));
  loadMine();
}

async function loadMine() {
  const kw = document.getElementById("mKw").value.trim();
  const status = document.getElementById("mStatus").value;
  let list = await api(`/api/reservations/mine?kw=${encodeURIComponent(kw)}&status=${status}`);
  // 分类过滤（进行中 = 待审核/已通过/使用中；历史 = 驳回/取消/完成）
  if (mineCat === "active") {
    list = list.filter((r) => ["pending", "approved", "in_use"].includes(r.status));
  } else if (mineCat === "history") {
    list = list.filter((r) => ["rejected", "cancelled", "used"].includes(r.status));
  }
  const body = document.getElementById("mineBody");
  if (!list.length) { body.innerHTML = `<tr><td colspan="7" class="empty">${t("empty.reservations")}</td></tr>`; return; }
  body.innerHTML = list.map((r) => {
    let btn = "-";
    const startMs = new Date((r.start_time || "").replace(" ", "T")).getTime();
    const freeCancel = Number.isFinite(startMs) && Date.now() <= startMs - 30 * 60 * 1000;
    if (r.status === "pending" || r.status === "approved" || r.status === "in_use") {
      const login = r.status === "approved"
        ? `<button class="btn sm primary" onclick="checkin(${r.id})">${t("btn.checkin")}</button>`
        : "";
      const finish = r.status === "in_use"
        ? `<button class="btn sm primary" onclick="checkout(${r.id})">${t("btn.checkout")}</button>`
        : "";
      const canSelf = freeCancel && (r.status === "pending" || r.status === "approved");
      const cancelBtn = canSelf
        ? `<button class="btn sm danger" onclick="cancelMine(${r.id})">${t("btn.cancel")}</button>`
        : `<button class="btn sm" onclick="requestCancel(${r.id})">${t("btn.requestCancel")}</button>`;
      btn = login + finish + cancelBtn;
    }
    return `<tr>
      <td data-label="${t("col.id")}">${esc(r.code || r.id)}</td>
      <td data-label="${t("col.equipment")}">${esc(tData('name', r.equipment_name))}</td>
      <td data-label="${t("col.start")}">${esc(r.start_time)}</td>
      <td data-label="${t("col.end")}">${esc(r.end_time)}</td>
      <td data-label="${t("col.purpose")}">${esc(r.purpose)}</td>
      <td data-label="${t("col.status")}">${resTag(r.status)}</td>
      <td data-label="${t("col.acts")}">${btn}</td>
    </tr>`;
  }).join("");
}

async function cancelMine(id) {
  if (!confirm(t("confirm.cancelRes"))) return;
  try {
    const r = await api(`/api/reservations/${id}/cancel`, { method: "POST" });
    alert(r.message || t("btn.cancel"));
    loadMine();
  } catch (err) { alert(err.message); }
}

async function requestCancel(id) {
  if (!confirm(t("confirm.requestCancel"))) return;
  try {
    const r = await api(`/api/reservations/${id}/cancel`, { method: "POST" });
    alert(r.message || t("btn.requestCancel"));
    loadMine();
  } catch (err) { alert(err.message); }
}

// 设备报修
function openRepairModal() {
  if (!curDetail) return;
  document.getElementById("repairEqId").value = curDetail.id;
  document.getElementById("repairEqName").textContent = tData('name', curDetail.name);
  document.getElementById("repairIssue").value = "";
  document.getElementById("repairMsg").className = "msg";
  document.getElementById("repairModal").classList.add("show");
}
function closeRepairModal() { document.getElementById("repairModal").classList.remove("show"); }

async function submitRepair() {
  const issue = document.getElementById("repairIssue").value.trim();
  const msg = document.getElementById("repairMsg");
  if (!issue) { msg.className = "msg err"; msg.textContent = t("err.issueRequired"); return; }
  try {
    const r = await api("/api/repairs", {
      method: "POST",
      body: JSON.stringify({ equipment_id: parseInt(document.getElementById("repairEqId").value, 10), issue }),
    });
    closeRepairModal();
    alert(r.message);
    loadEquip();
  } catch (err) {
    msg.className = "msg err"; msg.textContent = err.message;
  }
}

function repairTag(s) {
  const cls = { pending: "warn", handling: "info", fixed: "ok", closed: "muted" }[s] || "muted";
  return `<span class="tag ${cls}">${t("repair_status." + s) || s}</span>`;
}

async function loadMyRepairs() {
  const r = await api("/api/repairs");
  const body = document.getElementById("repairBody");
  const list = r.list || [];
  if (!list.length) { body.innerHTML = `<tr><td colspan="7" class="empty">${t("empty.repairs")}</td></tr>`; return; }
  body.innerHTML = list.map((x) => `<tr>
    <td data-label="${t("col.id")}">${x.id}</td>
    <td data-label="${t("col.equipment")}">${esc(tData('name', x.equipment_name))}</td>
    <td data-label="${t("col.issue")}">${esc(x.issue)}</td>
    <td data-label="${t("col.status")}">${repairTag(x.status)}</td>
    <td data-label="${t("col.handler")}">${esc(x.handler || "-")}</td>
    <td data-label="${t("col.handleNote")}">${esc(x.handle_note || "-")}</td>
    <td data-label="${t("col.createdAt")}">${esc(x.created_at)}</td>
  </tr>`).join("");
}

// 语言切换后重刷全部列表，避免其它面板残留旧语言
function refreshAfterLang() {
  renderWho();
  loadAnnouncements();
  loadCats();
  loadEquip();
  loadFavorites();
  loadMine();
  loadMyRepairs();
}
window.addEventListener("ers:langchange", refreshAfterLang);

// 启动：公告 + 分类 + 收藏状态 + 设备列表
loadAnnouncements();
loadCats();
loadFavIds().then(() => loadEquip());
