/* 预约时间表（周视图）——用户端与管理端共用
 * 用法：Timetable.render(container, rows, { mode:'user'|'admin', weekStart:Date, onClick:fn })
 * rows 来自 /api/equipment/{id}/schedule：含 start_time/end_time/status/user_name/...
 * 用户端姓名已由后端脱敏（张*），本人预约带 mine=true；管理端为完整身份。
 */
(function (g) {
  "use strict";
  var H0 = 8, H1 = 22; // 展示 08:00 - 22:00
  var SPAN = (H1 - H0) * 60;
  var WEEK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
  var WEEK_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  var CLS = {
    pending: "tt-pending",
    approved: "tt-approved",
    in_use: "tt-inuse",
    cancel_requested: "tt-cancelreq",
  };

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function ymd(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function hm(d) { return pad(d.getHours()) + ":" + pad(d.getMinutes()); }
  function parse(s) {
    var p = String(s || "").replace("T", " ").split(/[-: ]/).map(Number);
    return new Date(p[0], (p[1] || 1) - 1, p[2] || 1, p[3] || 0, p[4] || 0);
  }
  function weekStartOf(d) {
    var x = new Date(d.getTime());
    x.setHours(0, 0, 0, 0);
    x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
    return x;
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function statusName(s) {
    var k = "res_status." + s;
    if (g.t) { var v = g.t(k); if (v && v !== k) return v; }
    return s;
  }

  function render(el, rows, opts) {
    if (!el) return 0;
    opts = opts || {};
    var mode = opts.mode || "user";
    var week = opts.weekStart || weekStartOf(new Date());
    var labels = (g.getLang && g.getLang() === "en") ? WEEK_EN : WEEK;
    var days = [];
    for (var i = 0; i < 7; i++) days.push(new Date(week.getTime() + i * 86400000));

    var head = '<div class="tt-head"><div class="tt-corner"></div>' + days.map(function (d, idx) {
      var isToday = ymd(d) === ymd(new Date());
      return '<div class="tt-day-h' + (isToday ? " today" : "") + '"><b>' + labels[idx] + '</b>' +
        '<span>' + (d.getMonth() + 1) + '/' + d.getDate() + '</span></div>';
    }).join("") + '</div>';

    var axis = '<div class="tt-axis">';
    for (var h = H0; h <= H1; h++) {
      axis += '<div class="tt-h" style="top:' + (((h - H0) * 60 / SPAN) * 100) + '%">' + pad(h) + ':00</div>';
    }
    axis += '</div>';

    var cols = days.map(function (d, idx) {
      var lines = "";
      for (var hh = H0; hh < H1; hh++) {
        var band = (hh - H0) % 2 === 1 ? " odd" : "";
        lines += '<div class="tt-band' + band + '" style="top:' + (((hh - H0) * 60 / SPAN) * 100) +
          '%;height:' + ((60 / SPAN) * 100) + '%"></div>';
      }
      var slots = "";
      if (opts.onSlotClick) {
        for (var hs = H0; hs < H1; hs++) {
          var slotStart = new Date(d.getFullYear(), d.getMonth(), d.getDate(), hs, 0, 0);
          var past = slotStart.getTime() <= Date.now();
          slots += '<div class="tt-slot' + (past ? " past" : "") + '" data-day="' + ymd(d) +
            '" data-hour="' + hs + '" style="top:' + (((hs - H0) * 60 / SPAN) * 100) +
            '%;height:' + ((60 / SPAN) * 100) + '%"></div>';
        }
      }
      var blocks = "";
      (rows || []).forEach(function (r) {
        var s = parse(r.start_time), e = parse(r.end_time);
        var sameDay = ymd(s) === ymd(d);
        var spansMidnight = ymd(s) !== ymd(e) && ymd(d) > ymd(s) && ymd(d) <= ymd(e);
        if (!sameDay && !spansMidnight) return;
        var base = sameDay ? s : new Date(d.getFullYear(), d.getMonth(), d.getDate(), 0, 0);
        var startMin = Math.max(0, (base.getHours() * 60 + base.getMinutes()) - H0 * 60);
        var endMin = sameDay
          ? Math.min(SPAN, (e.getHours() * 60 + e.getMinutes()) - H0 * 60)
          : SPAN;
        if (endMin <= startMin) endMin = Math.min(SPAN, startMin + 30);
        if (startMin > SPAN - 24) { startMin = SPAN - 24; endMin = SPAN; }
        var top = (startMin / SPAN) * 100, hgt = ((endMin - startMin) / SPAN) * 100;
        var cls = CLS[r.status] || "";
        var name = r.mine ? (g.t ? g.t("tt.mineTag") : "我的预约") : (r.user_name || "—");
        var sub = r.department && mode === "admin" ? r.department : "";
        var compact = hgt < 7 ? " tight" : "";
        blocks += '<div class="tt-block ' + cls + (r.mine ? " mine" : "") + compact + '"' +
          ' style="top:' + top.toFixed(2) + '%;height:' + Math.max(hgt, 4).toFixed(2) + '%"' +
          ' data-id="' + (r.id || 0) + '" title="' + esc(name + " " + hm(s) + "-" + hm(e)) + '">' +
          '<span class="tt-name">' + esc(name) + (sub ? '<em>' + esc(sub) + '</em>' : '') + '</span>' +
          '<span class="tt-time">' + hm(s) + '–' + hm(e) + '</span></div>';
      });
      var nowLine = "";
      if (ymd(d) === ymd(new Date())) {
        var nowMin = new Date().getHours() * 60 + new Date().getMinutes() - H0 * 60;
        if (nowMin >= 0 && nowMin <= SPAN) {
          nowLine = '<div class="tt-now" style="top:' + ((nowMin / SPAN) * 100).toFixed(2) +
            '%"><span>' + (g.t ? g.t("tt.now") : "现在") + '</span></div>';
        }
      }
      var weekend = (idx >= 5) ? " weekend" : "";
      return '<div class="tt-col' + weekend + '" data-day="' + ymd(d) + '">' + lines + slots + nowLine + blocks + '</div>';
    }).join("");

    var counts = { pending: 0, approved: 0, in_use: 0, cancel_requested: 0 };
    (rows || []).forEach(function (r) { if (counts[r.status] != null) counts[r.status]++; });

    el.innerHTML = '<div class="tt">' +
      '<div class="tt-scroll"><div class="tt-head"><div class="tt-corner"></div>' + days.map(function (d, idx) {
        var isToday = ymd(d) === ymd(new Date());
        return '<div class="tt-day-h' + (isToday ? " today" : "") + (idx >= 5 ? " weekend" : "") +
          '"><b>' + labels[idx] + '</b><span>' + (d.getMonth() + 1) + '/' + d.getDate() + '</span></div>';
      }).join("") + '</div>' +
      '<div class="tt-main">' + axis + '<div class="tt-cols">' + cols + '</div></div></div>' +
      '<div class="tt-legend">' +
      ['pending', 'approved', 'in_use', 'cancel_requested'].map(function (s) {
        return '<span class="tt-chip"><i class="tt-dot ' + CLS[s] + '"></i>' + esc(statusName(s)) +
          '<b>' + counts[s] + '</b></span>';
      }).join("") +
      (mode === "user" ? '<span class="tt-private">' + esc(g.t ? g.t("tt.hintUser") : "") + '</span>' : '<span class="tt-private">' + esc(g.t ? g.t("tt.hintAdmin") : "") + '</span>') +
      '</div></div>';

    if (opts.onSlotClick) {
      el.querySelectorAll(".tt-slot:not(.past)").forEach(function (s) {
        s.addEventListener("click", function () {
          el.querySelectorAll(".tt-slot.sel").forEach(function (x) { x.classList.remove("sel"); });
          s.classList.add("sel");
          opts.onSlotClick(s.getAttribute("data-day"), Number(s.getAttribute("data-hour")));
        });
      });
    }
    if (opts.onClick) {
      el.querySelectorAll(".tt-block").forEach(function (b) {
        b.setAttribute("data-clickable", "1");
        b.addEventListener("click", function () {
          var id = Number(b.getAttribute("data-id") || 0);
          var row = (rows || []).filter(function (r) { return Number(r.id) === id; })[0];
          if (row) opts.onClick(row, b);
        });
      });
    }
    return (rows || []).length;
  }

  g.Timetable = { render: render, weekStartOf: weekStartOf, ymd: ymd, parse: parse, hm: hm };
})(window);
