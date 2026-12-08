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
  if (p === "home") loadHome();
  if (p === "mine") loadMine();
  if (p === "favorites") loadFavorites();
  if (p === "repairs") loadMyRepairs();
}

// 通知公告：顶部只展示最新一条，完整列表进入首页通知区
let announceCache = [];
async function loadAnnouncements() {
  try {
    const r = await api("/api/announcements");
    const list = (r.list || []).filter((a) => a.active);
    announceCache = list;
    const box = document.getElementById("announceBox");
    if (!list.length) { box.style.display = "none"; return; }
    const a = list[0];
    box.innerHTML = `<div class="announce-item compact"><b>📢 ${esc(a.title)}</b><span>${esc((a.content || "").slice(0, 120))}${(a.content || "").length > 120 ? "…" : ""}</span><button class="link-btn" onclick="openAnnounce(${a.id})">${t("home.view")}</button></div>`;
    box.style.display = "block";
  } catch (e) { /* 无公告不展示 */ }
}

function openAnnounce(id) {
  const a = announceCache.find((x) => x.id === id);
  if (!a) return;
  document.getElementById("announceTitle").textContent = a.title || "";
  document.getElementById("announceTime").textContent = a.created_at || a.published_at || "";
  document.getElementById("announceContent").innerHTML = esc(a.content || "").replace(/\n/g, "<br>");
  document.getElementById("announceModal").classList.add("show");
}
function closeAnnounceModal() { document.getElementById("announceModal").classList.remove("show"); }

// 首页：平台概览、平台矩阵、分类、实时动态与近 7 天排行
let rankMode = "book";
let homeData = null;

async function loadHome() {
  try {
    const d = await api("/api/home");
    homeData = d;
    const st = d.stats || {};
    const stats = [
      ["home.statEquip", st.total_equipment || 0],
      ["home.statAvailable", st.available || 0],
      ["home.statBook7", st.week_reservations || 0],
      ["home.statUsers", st.total_users || 0],
    ];
    document.getElementById("homeStats").innerHTML = stats.map(([k, v]) =>
      `<div class="home-stat"><span class="home-stat-n">${v}</span><span class="home-stat-l">${t(k)}</span></div>`).join("");

    // 通知公告
    const notices = d.notices || [];
    document.getElementById("homeNotices").innerHTML = notices.length
      ? notices.slice(0, 4).map((a) => `<button class="home-notice-row" onclick="openAnnounce(${a.id})"><b>${esc(a.title)}</b><span>${esc((a.content || "").slice(0, 54))}${(a.content || "").length > 54 ? "…" : ""}</span><small>${esc(a.created_at || a.published_at || "")}</small></button>`).join("")
      : `<div class="empty compact">${t("home.noticeEmpty")}</div>`;

    // 实时动态
    const live = d.live || [];
    document.getElementById("homeLive").innerHTML = live.length
      ? live.slice(0, 6).map((r) => `<div class="home-live-row"><div><b>${esc(tData("name", r.equipment_name))}</b><span>${esc(t("home.liveBy", { name: r.user_name || "预约用户" }))}</span></div><small>${esc(r.start_time)} ~ ${esc(r.end_time)}</small></div>`).join("")
      : `<div class="empty compact">${t("home.liveEmpty")}</div>`;

    renderHomeRank();
    renderHomeUnits(d.units || []);
    renderHomeCats(d.categories || []);
  } catch (e) { /* 首页失败不回滚其它面板 */ }
}

function setRankMode(m) {
  rankMode = m;
  document.querySelectorAll(".seg-mini button").forEach((b) => b.classList.toggle("on", b.dataset.rank === m));
  renderHomeRank();
}

function renderHomeRank() {
  if (!homeData) return;
  const list = (rankMode === "fav" ? homeData.top_favorites : homeData.top_booking) || [];
  document.getElementById("homeRank").innerHTML = list.length
    ? list.slice(0, 5).map((r, i) => `<button class="home-rank-row" onclick="openEquipDetail(${r.equipment_id})"><span class="rank-no">${i + 1}</span><span class="rank-name"><b>${esc(tData("name", r.name))}</b><small>${esc(tCat(r.category) || "")}</small></span><span class="rank-count">${rankMode === "fav" ? t("home.favCount", { n: r.count }) : t("home.bookCount", { n: r.count })}</span></button>`).join("")
    : `<div class="empty compact">${t("home.rankEmpty")}</div>`;
}

function renderHomeUnits(units) {
  const sel = document.getElementById("bUnit");
  if (sel) {
    const cur = sel.value;
    sel.innerHTML = `<option value="">${t("filter.allUnit")}</option>` +
      units.map((u) => `<option value="${esc(u.name)}">${esc(tData("unit", u.name) || u.name)}（${u.count}）</option>`).join("");
    sel.value = cur;
  }
  document.getElementById("homeUnits").innerHTML = units.length
    ? units.slice(0, 8).map((u) => `<button class="home-unit" data-unit="${esc(u.name)}" onclick="filterByUnit(this.dataset.unit)"><b>${esc(tData("unit", u.name) || u.name)}</b><span>${t("home.unitCount", { n: u.count })}</span></button>`).join("")
    : `<div class="empty compact">${t("common.none")}</div>`;
}

function renderHomeCats(cats) {
  document.getElementById("homeCats").innerHTML = cats.length
    ? cats.slice(0, 10).map((c) => `<button class="home-cat" data-cat="${esc(c.name)}" onclick="filterByCat(this.dataset.cat)"><b>${esc(tCat(c.name))}</b><span>${c.count}</span></button>`).join("")
    : `<div class="empty compact">${t("common.none")}</div>`;
}

function filterByUnit(unit) {
  const sel = document.getElementById("bUnit");
  if (sel) sel.value = unit;
  switchPanel("browse");
  loadEquip();
}
function filterByCat(cat) {
  const sel = document.getElementById("bCat");
  if (sel) sel.value = cat;
  switchPanel("browse");
  loadEquip();
}

// 设备分类筛选
async function loadCats() {
  try {
    const r = await api("/api/equipment-categories");
    const sel = document.getElementById("bCat");
    sel.innerHTML = `<option value="">${t("filter.allCat")}</option>` +
      (r.categories || []).map((c) => `<option value="${esc(c)}">${esc(tCat(c))}</option>`).join("");
    const quick = document.getElementById("quickCats");
    if (quick) {
      quick.innerHTML = `<span class="quick-label">${t("search.quick")}</span>` +
        (r.categories || []).slice(0, 7).map((c) =>
          `<button type="button" class="chip" data-cat="${esc(c)}" onclick="setCatChip(this)">${esc(tCat(c))}</button>`).join("");
    }
  } catch (e) { /* 分类加载失败不阻塞 */ }
}

function setCatChip(el) {
  const cat = el.dataset.cat || "";
  const sel = document.getElementById("bCat");
  sel.value = sel.value === cat ? "" : cat;
  document.querySelectorAll("#quickCats .chip").forEach((c) => c.classList.toggle("on", c.dataset.cat === sel.value));
  loadEquip();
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

let equipCache = {};

function rememberEquip(list) {
  (list || []).forEach((e) => { if (e && e.id != null) equipCache[e.id] = e; });
}

function equipName(e) {
  return tData("name", e.name) || e.name || "";
}

const SPEC_I18N = {
  "zh-TW": { "分辨率": "解析度", "波长范围": "波長範圍", "光谱带宽": "光譜頻寬", "电子枪": "電子槍", "磁场强度": "磁場強度", "共振频率": "共振頻率", "加速电压": "加速電壓", "放大倍数": "放大倍率" },
  "en": { "分辨率": "Resolution", "波长范围": "Wavelength range", "光谱带宽": "Spectral bandwidth", "电子枪": "Electron gun", "磁场强度": "Field strength", "共振频率": "Resonance frequency", "加速电压": "Accelerating voltage", "放大倍数": "Magnification" },
};

function specLabel(s) {
  return (SPEC_I18N[getLang()] || {})[s] || s;
}

function specChips(e) {
  const lines = String(e.specs || "").split(/\n|；|;/).map((x) => x.trim()).filter(Boolean);
  const picked = lines.slice(0, 2).map((x) => x.split(/[:：]/)[0].trim()).filter(Boolean);
  return picked.length ? `<div class="eq-spec">${picked.map((x) => `<span>${esc(specLabel(x))}</span>`).join("")}</div>` : "";
}

function equipCard(e) {
  const canBook = e.status === "available";
  const name = equipName(e);
  const img = e.has_image
    ? `<img src="/api/equipment/${e.id}/image?kind=device" alt="${esc(name)}" loading="lazy" />`
    : "";
  return `<article class="eq-card">
    <div class="eq-cover ${e.has_image ? "" : "ph"}" onclick="openEquipDetail(${e.id})">
      ${img}${equipTag(e.status)}${favBtn(e.id)}
    </div>
    <div class="eq-body">
      <div class="eq-cat">${esc(tCat(e.category) || t("common.other"))}</div>
      <div class="eq-title" onclick="openEquipDetail(${e.id})" title="${esc(name)}">${esc(name)}</div>
      <div class="eq-meta"><span>${esc(e.model || "-")}</span><span>${esc(tData("loc", e.location) || "-")}</span></div>
      <div class="eq-desc">${esc(tData("desc", e.description) || "")}</div>
      ${specChips(e)}
      <div class="eq-foot">
        <span class="owner">${t("col.manager")}：${esc(tData("owner", e.manager) || "-")}</span>
        <button class="btn sm ghost" onclick="openEquipDetail(${e.id})">${t("equip.view")}</button>
        ${canBook
          ? `<button class="btn sm primary" onclick="openResFor(${e.id}, event)">${t("equip.book")}</button>`
          : `<span class="tag ${EQUIP_TAG[e.status]}">${t("equip_status." + e.status)}</span>`}
      </div>
    </div>
  </article>`;
}

function renderEquipCards(list, boxId, emptyText) {
  const box = document.getElementById(boxId);
  rememberEquip(list);
  box.innerHTML = (list && list.length)
    ? list.map(equipCard).join("")
    : `<div class="eq-empty empty">${emptyText}</div>`;
}

// 设备详情：仪器信息 / 预约资源 / 同类仪器（借鉴湖南大学大型仪器共享平台的详情页分区）
let curDetail = null; // 当前查看的设备（供报修）

function switchDetailTab(name) {
  document.querySelectorAll("#detailTabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll("#detailModal .tab-pane").forEach((p) => p.classList.toggle("active", p.id === "pane-" + name));
}

function specRows(raw) {
  return String(raw || "").split(/\n/).map((line) => line.trim()).filter(Boolean).map((line) => {
    const idx = line.search(/[:：]/);
    if (idx > 0) return [specLabel(line.slice(0, idx).trim()), line.slice(idx + 1).trim()];
    return ["参数", line];
  });
}

async function openEquipDetail(id) {
  const d = await api(`/api/equipment/${id}`);
  curDetail = d;
  rememberEquip([d]);

  const name = equipName(d);
  document.getElementById("detailName").textContent = name;
  document.getElementById("detailCat").textContent = tCat(d.category) || t("common.other");
  document.getElementById("detailStatus").innerHTML = equipTag(d.status);
  document.getElementById("detailSub").textContent = [d.model, tData("loc", d.location)].filter(Boolean).join(" · ");
  document.getElementById("detailLead").textContent = (tData("desc", d.description) || d.features || "").split(/\n/)[0];

  // 海报区：设备图 + 平台截图
  const gal = document.getElementById("detailGallery");
  const shots = [];
  if (d.has_image) shots.push(`<figure><img src="/api/equipment/${d.id}/image?kind=device&t=${Date.now()}" alt="${esc(name)}"><span class="g-cap">${t("detail.deviceImage")}</span></figure>`);
  if (d.has_screen) shots.push(`<figure><img src="/api/equipment/${d.id}/image?kind=screen&t=${Date.now()}" alt=""><span class="g-cap">${t("detail.screenImage")}</span></figure>`);
  gal.className = "detail-gallery" + (shots.length > 1 ? " with-screen" : "");
  gal.innerHTML = shots.length ? shots.join("") : `<div class="g-empty"><b>⚙</b><span>${t("detail.galleryEmpty")}</span></div>`;

  // 关键标签
  const chips = [
    d.asset_no ? `${t("equip.assetNo")} ${esc(d.asset_no)}` : "",
    d.spec ? `${t("equip.spec")} ${esc(d.spec)}` : "",
    d.manager ? `${t("col.manager")} ${esc(tData("owner", d.manager))}` : "",
    d.fee_internal ? esc(d.fee_internal) : "",
  ].filter(Boolean);
  document.getElementById("detailChips").innerHTML = chips.map((x) => `<span>${x}</span>`).join("");

  const bookBtn = document.getElementById("detailBookBtn");
  bookBtn.disabled = d.status !== "available";
  bookBtn.textContent = d.status === "available" ? t("detail.book") : t("equip_status." + d.status);

  // 使用统计条（使用者 / 预约次数 / 总机时 / 收藏）
  const st = d.stats || { users: 0, books: 0, hours: 0, favs: 0 };
  document.getElementById("detailStats").innerHTML = [
    ["detail.statsUsers", st.users],
    ["detail.statsBooks", st.books],
    ["detail.statsHours", st.hours],
    ["detail.statsFavs", st.favs],
  ].map(([k, v]) => `<div class="stat"><span class="stat-n">${v}</span><span class="stat-l">${t(k)}</span></div>`).join("");

  // 仪器介绍：顶部已展示功能首行，这里仅补充其余内容，避免整段重复
  const intro = document.getElementById("detailIntro");
  const introLines = (d.features || "").split(/\n/).map(s => s.trim()).filter(Boolean);
  const introBody = introLines.slice(1).join("\n");
  if (introBody) {
    intro.style.display = "block";
    intro.innerHTML = `<div class="doc-title">${t("detail.intro")}</div><div class="doc-body">${esc(introBody).replace(/\n/g, "<br>")}</div>`;
  } else { intro.style.display = "none"; }

  // 档案信息
  const items = [
    ["col.category", tCat(d.category)], ["col.model", d.model],
    ["col.location", tData("loc", d.location)], ["col.manager", tData("owner", d.manager)],
    ["equip.assetNo", d.asset_no], ["equip.spec", d.spec],
    ["equip.manufacturer", d.manufacturer], ["equip.origin", tData("origin", d.origin)],
    ["equip.belongUnit", tData("unit", d.belong_unit)], ["equip.useNature", tData("nature", d.use_nature)],
    ["equip.purchaseDate", d.purchase_date],
    ["equip.ownerPhone", d.owner_phone], ["equip.ownerEmail", d.owner_email],
    ["detail.contact", d.contact],
  ].filter(([, v]) => v);
  document.getElementById("detailInfo").innerHTML = `
    <div class="d-item"><span class="d-k">${t("col.status")}</span><span class="d-v">${equipTag(d.status)}</span></div>
    ${items.map(([k, v]) => `<div class="d-item"><span class="d-k">${t(k)}</span><span class="d-v">${esc(v)}</span></div>`).join("")}`;

  // 收费标准
  const fee = document.getElementById("detailFee");
  if (d.fee_internal || d.fee_external || d.fee_note) {
    fee.style.display = "block";
    fee.innerHTML = `<div class="fee-title">${t("detail.fee")}</div>
      ${d.fee_internal ? `<div class="fee-row"><span>${t("detail.feeInternal")}</span><b>${esc(d.fee_internal)}</b></div>` : ""}
      ${d.fee_external ? `<div class="fee-row"><span>${t("detail.feeExternal")}</span><b>${esc(d.fee_external)}</b></div>` : ""}
      ${d.fee_note ? `<div class="fee-note">${esc(d.fee_note)}</div>` : ""}`;
  } else { fee.style.display = "none"; fee.innerHTML = ""; }

  // 技术资料：功能特色 / 样品要求 / 使用说明 / 备注
  const docs = [
    ["detail.features", d.features],
    ["detail.noteSample", d.note_sample],
    ["detail.noteUsage", d.note_usage],
    ["detail.remark", d.remark],
  ].filter(([, v]) => v);
  document.getElementById("detailDocs").innerHTML = docs.map(([k, v]) => `
    <div class="doc-sec"><div class="doc-title">${t(k)}</div><div class="doc-body">${esc(v).replace(/\n/g, "<br>")}</div></div>`).join("");

  // 技术参数
  const rows = specRows(d.specs);
  document.getElementById("detailSpecs").innerHTML = rows.length
    ? `<table><tbody>${rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</tbody></table>`
    : `<div class="spec-empty">${t("detail.specsEmpty")}</div>`;
  const metaItems = [
    ["equip.assetNo", d.asset_no], ["equip.spec", d.spec],
    ["equip.manufacturer", d.manufacturer], ["equip.origin", tData("origin", d.origin)],
    ["equip.belongUnit", tData("unit", d.belong_unit)], ["equip.purchaseDate", d.purchase_date],
    ["equip.useNature", tData("nature", d.use_nature)],
  ].filter(([, v]) => v);
  document.getElementById("detailSpecMeta").innerHTML = metaItems.length
    ? metaItems.map(([k, v]) => `<div class="d-item"><span class="d-k">${t(k)}</span><span class="d-v">${esc(v)}</span></div>`).join("")
    : "";

  // 预约排期 + 使用记录
  const sch = document.getElementById("detailSchedule");
  let ttRows = [];
  try {
    const sd = await api(`/api/equipment/${id}/schedule`);
    ttRows = sd.list || [];
  } catch (e) { ttRows = d.schedule || []; }
  if (!ttRows.length) {
    sch.innerHTML = `<div class="empty compact">${t("empty.noSchedule")}</div>`;
  } else {
    sch.innerHTML = `<div id="ttDetailBox" class="tt-wrap" style="--tt-h:360px"></div>`;
    Timetable.render(document.getElementById("ttDetailBox"), ttRows, { mode: "user" });
  }
  const hist = document.getElementById("detailHistory");
  hist.innerHTML = (d.usage_history && d.usage_history.length)
    ? d.usage_history.map((r) => `<div class="s-row"><span class="s-time">${esc(r.start_time)} ~ ${esc(r.end_time)}</span><span>${esc(r.user_name)}</span>${userTypeTag(r.user_type)}${resTag(r.status)}</div>`).join("")
    : `<div class="empty compact">${t("empty.noHistory")}</div>`;

  // 同类仪器
  const sim = document.getElementById("detailSimilar");
  sim.innerHTML = (d.similar && d.similar.length)
    ? `<div class="sim-list">${d.similar.map((e) => `
        <div class="sim-item">
          ${e.has_image ? `<img class="sim-thumb" src="/api/equipment/${e.id}/image?kind=device&t=${Date.now()}" alt="">` : `<span class="eq-thumb ph"></span>`}
          <div class="sim-meta"><a href="javascript:void(0)" onclick="openEquipDetail(${e.id})">${esc(tData("name", e.name))}</a><span class="mini-hint">${esc(tCat(e.category))} · ${esc(e.model || "-")} · ${esc(tData("loc", e.location) || "-")}</span></div>
          <span class="tag ${EQUIP_TAG[e.status]}">${t("equip_status." + e.status)}</span>
        </div>`).join("")}</div>`
    : `<div class="empty">${t("detail.noSimilar")}</div>`;

  switchDetailTab("info");
  const modal = document.querySelector("#detailModal .detail-modal");
  if (modal) modal.scrollTop = 0;
  document.getElementById("detailModal").classList.add("show");
}

function bookCurrentDetail() {
  if (!curDetail) return;
  if (curDetail.status !== "available") return;
  const d = curDetail;
  closeDetailModal();
  openResModal(d.id, equipName(d));
}

function showDetailSchedule() {
  switchDetailTab("res");
  const box = document.querySelector("#detailModal .detail-modal");
  const tabs = document.getElementById("detailTabs");
  if (box && tabs) box.scrollTop = tabs.offsetTop - 12;
}

function closeDetailModal() { document.getElementById("detailModal").classList.remove("show"); }

// 设备排期加载（预约冲突可视化：时间表，姓名脱敏）
let resScheduleRows = [], resScheduleWeek = null;

function renderResSchedule() {
  const box = document.getElementById("scheduleList");
  const hint = document.getElementById("scheduleHint");
  if (!box || !resScheduleWeek) return;
  hint.textContent = t("schedule.hint", { n: resScheduleRows.length }) + t("schedule.clickHint");
  box.innerHTML = `<div id="ttResBox" class="tt-wrap" style="--tt-h:460px"></div>`;
  function fillResSlot(day, startMinutes, endMinutes) {
    const st = new Date(day + "T00:00:00");
    st.setMinutes(startMinutes, 0, 0);
    const en = new Date(day + "T00:00:00");
    en.setMinutes(endMinutes, 0, 0);
    document.getElementById("resStart").value = localInput(st);
    document.getElementById("resEnd").value = localInput(en);
    document.querySelectorAll("#quickDates .quick-date").forEach((b) => b.classList.remove("on"));
    const msg = document.getElementById("resMsg");
    msg.className = "msg ok";
    msg.textContent = t("schedule.slotPicked", {
      s: localInput(st).replace("T", " "),
      e: localInput(en).replace("T", " "),
    });
  }

  Timetable.render(document.getElementById("ttResBox"), resScheduleRows, {
    mode: "user",
    weekStart: resScheduleWeek,
    onWeekNav(week) { resScheduleWeek = week; renderResSchedule(); },
    onSlotClick(day, minutes) { fillResSlot(day, minutes, minutes + 30); },
    onSlotRange(day, startMinutes, endMinutes) { fillResSlot(day, startMinutes, endMinutes); },
  });
}

async function loadSchedule(eid) {
  const box = document.getElementById("scheduleList");
  box.innerHTML = `<div class="empty">${t("schedule.loading")}</div>`;
  resScheduleRows = [];
  resScheduleWeek = Timetable.weekStartOf(new Date());
  try {
    const today = new Date();
    const end = new Date(today.getTime() + 21 * 86400000);
    const d = await api(`/api/equipment/${eid}/schedule?start=${Timetable.ymd(today)}&end=${Timetable.ymd(end)}`);
    resScheduleRows = d.list || [];
    renderResSchedule();
  } catch (err) {
    box.innerHTML = `<div class="empty">${t("schedule.fail")}</div>`;
  }
}

// 设备查询
async function loadEquip() {
  const kw = document.getElementById("bKw").value.trim();
  const status = document.getElementById("bStatus").value;
  const category = document.getElementById("bCat").value;
  const unit = document.getElementById("bUnit").value;
  const list = await api(`/api/equipment?kw=${encodeURIComponent(kw)}&status=${status}&category=${encodeURIComponent(category)}&unit=${encodeURIComponent(unit)}`);
  const cnt = document.getElementById("equipCount");
  if (cnt) cnt.textContent = t("search.count", { n: list.length });
  document.querySelectorAll("#quickCats .chip").forEach((c) => c.classList.toggle("on", c.dataset.cat === category));
  renderEquipCards(list, "browseBody", t("empty.equipment"));
}

// 我的收藏
async function loadFavorites() {
  const list = await api(`/api/equipment`);
  const favs = list.filter((e) => favIds.has(e.id));
  renderEquipCards(favs, "favBody", t("empty.favorites"));
}

function openResFor(id, ev) {
  if (ev) { ev.stopPropagation(); ev.preventDefault(); }
  const e = equipCache[id];
  if (!e) { openEquipDetail(id); return; }
  openResModal(id, equipName(e));
}

function pad2(n) { return String(n).padStart(2, "0"); }
function localInput(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function setQuickDate(kind) {
  const now = new Date();
  const target = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (kind === "today") {
    // 今天
  } else if (kind === "tomorrow") {
    target.setDate(target.getDate() + 1);
  } else if (kind === "sat") {
    const diff = (6 - now.getDay() + 7) % 7;
    target.setDate(target.getDate() + diff);
  } else if (kind === "sun") {
    const diff = (7 - now.getDay()) % 7;
    target.setDate(target.getDate() + diff);
  }
  let sh = 9, eh = 12;
  const sameDay = target.toDateString() === now.toDateString();
  if (sameDay) {
    const mins = now.getHours() * 60 + now.getMinutes();
    if (mins >= 23 * 60) {
      target.setDate(target.getDate() + 1);
      sh = 9; eh = 12;
    } else if (mins >= 7 * 60) {
      sh = Math.min(23, Math.floor(mins / 60) + 1);
      eh = sh + 2;
      if (eh > 24) { target.setDate(target.getDate() + 1); sh = 9; eh = 12; }
    }
  }
  const st = new Date(target.getFullYear(), target.getMonth(), target.getDate(), sh, 0);
  const en = new Date(target.getFullYear(), target.getMonth(), target.getDate(), eh, 0);
  document.getElementById("resStart").value = localInput(st);
  document.getElementById("resEnd").value = localInput(en);
  document.querySelectorAll("#quickDates .quick-date").forEach((b) => b.classList.toggle("on", b.dataset.q === kind));
}

// 预约弹窗
function openResModal(id, name) {
  document.getElementById("resEqId").value = id;
  document.getElementById("resEqName").textContent = name;
  document.getElementById("resMsg").className = "msg";
  document.getElementById("resStart").value = "";
  document.getElementById("resEnd").value = "";
  document.getElementById("resStart").min = localInput(new Date());
  document.getElementById("resPurpose").value = "";
  document.querySelectorAll("#quickDates .quick-date").forEach((b) => b.classList.remove("on"));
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
    loadHome();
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
  loadHome();
  loadEquip();
  loadFavorites();
  loadMine();
  loadMyRepairs();
}
window.addEventListener("ers:langchange", refreshAfterLang);

// 启动：首页 + 公告 + 分类 + 收藏状态 + 设备列表
loadHome();
loadAnnouncements();
loadCats();
loadFavIds().then(() => loadEquip());
