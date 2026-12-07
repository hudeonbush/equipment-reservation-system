/*
 * 实验设备预约系统使用须知（用户协议与个人信息保护规则）
 * 登录/用户端/管理端不自动弹出；仅在进入注册页时强制弹出。
 * 注册前必须停留阅读至少 5 秒，按钮才可点击继续。
 */
(function () {
  "use strict";

  var DEFAULT_VERSION = "2026-12-06.4";
  var GATE_SECONDS = 5;
  var meta = {};
  var cardHtml = "";
  var modal = null;
  var bodyEl = null;
  var ackBtn = null;
  var closeBtn = null;
  var declineBtn = null;
  var hintEl = null;
  var loadPromise = null;
  var gateTimer = null;
  var gateConfirmed = false;

  async function loadMeta() {
    if (meta.version) return meta;
    try {
      var res = await fetch("/api/privacy-meta", { cache: "no-store" });
      if (res.ok) meta = await res.json();
    } catch (e) {
      meta = {};
    }
    if (!meta.version) meta.version = DEFAULT_VERSION;
    return meta;
  }

  function loadNotice() {
    if (cardHtml) return Promise.resolve(cardHtml);
    if (loadPromise) return loadPromise;
    loadPromise = fetch("/privacy-content.html", { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("notice unavailable");
        return res.text();
      })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var card = doc.querySelector(".card");
        if (!card) throw new Error("notice content missing");
        card.querySelectorAll(".back").forEach(function (el) { el.remove(); });
        cardHtml = card.innerHTML;
        return cardHtml;
      })
      .catch(function (err) {
        loadPromise = null;
        throw err;
      });
    return loadPromise;
  }

  function ensureModal() {
    if (modal) return;
    modal = document.createElement("div");
    modal.className = "privacy-modal";
    modal.id = "privacyModal";
    modal.hidden = true;
    modal.innerHTML =
      '<div class="privacy-dialog" role="dialog" aria-modal="true" aria-labelledby="privacyModalTitle">' +
        '<div class="privacy-head">' +
          '<div>' +
            '<h3 id="privacyModalTitle">实验设备预约系统使用须知</h3>' +
            '<div class="privacy-meta-line" id="privacyModalMeta"></div>' +
          '</div>' +
          '<button type="button" class="privacy-close" id="privacyCloseBtn" aria-label="关闭">×</button>' +
        '</div>' +
        '<div class="privacy-body" id="privacyModalBody"></div>' +
        '<div class="privacy-foot">' +
          '<span class="hint" id="privacyModalHint"></span>' +
          '<div class="privacy-actions">' +
            '<button type="button" class="privacy-decline" id="privacyDeclineBtn" hidden>暂不注册，返回登录</button>' +
            '<button type="button" class="btn primary" id="privacyAckBtn">我已阅读</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);

    bodyEl = modal.querySelector("#privacyModalBody");
    ackBtn = modal.querySelector("#privacyAckBtn");
    closeBtn = modal.querySelector("#privacyCloseBtn");
    declineBtn = modal.querySelector("#privacyDeclineBtn");
    hintEl = modal.querySelector("#privacyModalHint");

    closeBtn.addEventListener("click", function () {
      if (modal.dataset.gate === "1") return;
      hideModal();
    });
    modal.addEventListener("click", function (e) {
      if (e.target === modal && modal.dataset.gate !== "1") hideModal();
    });
    declineBtn.addEventListener("click", function () {
      gateConfirmed = false;
      hideModal();
      if (typeof window.switchTab === "function") window.switchTab("login");
    });
    ackBtn.addEventListener("click", function () {
      if (ackBtn.disabled) return;
      if (modal.dataset.gate === "1") {
        gateConfirmed = true;
      }
      hideModal();
    });
    document.addEventListener("keydown", function (e) {
      if (modal.hidden || e.key !== "Escape") return;
      if (modal.dataset.gate !== "1") hideModal();
    });
  }

  function clearGateTimer() {
    if (gateTimer) {
      clearInterval(gateTimer);
      gateTimer = null;
    }
  }

  function startGateCountdown() {
    clearGateTimer();
    var remaining = GATE_SECONDS;
    ackBtn.disabled = true;
    ackBtn.textContent = "请阅读（" + remaining + "s）";
    hintEl.textContent = "请阅读以下条款，5 秒后可继续注册";
    gateTimer = setInterval(function () {
      remaining -= 1;
      if (remaining <= 0) {
        clearGateTimer();
        ackBtn.disabled = false;
        ackBtn.textContent = "我已阅读，继续注册";
        hintEl.textContent = "5 秒阅读时间已满，可以继续注册";
      } else {
        ackBtn.textContent = "请阅读（" + remaining + "s）";
      }
    }, 1000);
  }

  function applyMeta() {
    bodyEl.querySelectorAll("[data-privacy]").forEach(function (el) {
      var key = el.getAttribute("data-privacy");
      if (meta[key]) el.textContent = meta[key];
    });
    var email = (meta.email || "").trim();
    [bodyEl.querySelector("#privacyEmailLink"), bodyEl.querySelector("#privacyEmailLink2")]
      .filter(Boolean)
      .forEach(function (a) {
        if (email) {
          a.textContent = email;
          a.href = "mailto:" + email;
        } else {
          a.textContent = "请通过设备管理员联系";
          a.removeAttribute("href");
        }
      });
    var phoneWrap = bodyEl.querySelector("#privacyPhoneWrap");
    if (phoneWrap && (meta.phone || "").trim()) phoneWrap.style.display = "";
    var metaLine = modal.querySelector("#privacyModalMeta");
    if (metaLine) {
      metaLine.textContent =
        "运营者：" + (meta.controller || "实验设备预约系统运营单位");
    }
  }

  function hideModal() {
    if (!modal) return;
    clearGateTimer();
    modal.hidden = true;
    document.body.classList.remove("privacy-lock");
  }

  function showModal(opts) {
    opts = opts || {};
    ensureModal();
    var gate = opts.mode === "register";
    modal.dataset.gate = gate ? "1" : "0";
    modal.querySelector("#privacyModalTitle").textContent =
      gate ? "注册前请阅读并同意使用须知" : "实验设备预约系统使用须知";
    closeBtn.hidden = gate;
    declineBtn.hidden = !gate;
    modal.hidden = false;
    document.body.classList.add("privacy-lock");
    if (gate) {
      gateConfirmed = false;
      ackBtn.disabled = true;
      ackBtn.textContent = "请阅读（" + GATE_SECONDS + "s）";
      hintEl.textContent = "请阅读以下条款，5 秒后可继续注册";
    } else {
      ackBtn.disabled = false;
      ackBtn.textContent = "我已阅读并关闭";
      hintEl.textContent = "";
    }
    bodyEl.scrollTop = 0;
  }

  async function open(opts) {
    opts = opts || {};
    showModal(opts);
    bodyEl.innerHTML = '<p style="padding:24px 0;color:#64748b">正在加载使用须知…</p>';
    try {
      await loadMeta();
      await loadNotice();
      bodyEl.innerHTML = cardHtml;
      applyMeta();
      if (opts.mode === "register") {
        startGateCountdown();
      }
    } catch (e) {
      bodyEl.innerHTML =
        '<p style="padding:24px 0;color:#b42318">使用须知加载失败，请刷新页面后重试；如仍失败，请联系设备管理员。</p>';
      if (opts.mode === "register") {
        ackBtn.disabled = true;
        hintEl.textContent = "使用须知未加载，暂不能注册";
      }
    }
  }

  window.openPrivacyNotice = function (event) {
    if (event) {
      event.preventDefault();
      event.stopPropagation();
    }
    open({ mode: "read" });
    return false;
  };
  window.ersPrivacy = {
    open: open,
    requireRegistrationNotice: function () {
      return open({ mode: "register" });
    },
    registrationConfirmed: function () { return gateConfirmed; },
    declineRegistration: function () {
      gateConfirmed = false;
      hideModal();
      if (typeof window.switchTab === "function") window.switchTab("login");
    },
    version: function () { return meta.version || DEFAULT_VERSION; }
  };
})();
