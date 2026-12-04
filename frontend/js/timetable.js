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

    var cols = days.map(function (d) {
      var lines = "";
      for (var hh = H0; hh < H1; hh++) {
        lines += '<div class="tt-line" style="top:' + (((hh - H0) * 60 / SPAN) * 100) + '%"></div>';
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
        var top = (startMin / SPAN) * 100, hgt = ((endMin - startMin) / SPAN) * 100;
        var cls = CLS[r.status] || "";
        var name = r.mine ? (g.t ? g.t("tt.mineTag") : "我的预约") : (r.user_name || "—");
        var sub = r.department && mode === "admin" ? r.department : "";
        blocks += '<div class="tt-block ' + cls + (r.mine ? " mine" : "") + '"' +
          ' style="top:' + top.toFixed(2) + '%;height:' + Math.max(hgt, 3).toFixed(2) + '%"' +
          ' data-id="' + (r.id || 0) + '" title="' + esc(name + " " + hm(s) + "-" + hm(e)) + '">' +
          '<span class="tt-name">' + esc(name) + '</span>' +
          (sub ? '<span class="tt-sub">' + esc(sub) + '</span>' : '') +
          '<span class="tt-time">' + hm(s) + '–' + hm(e) + '</span></div>';
      });
      return '<div class="tt-col" data-day="' + ymd(d) + '">' + lines + blocks + '</div>';
    }).join("");

    el.innerHTML = '<div class="tt">' + head +
      '<div class="tt-main">' + axis + '<div class="tt-cols">' + cols + '</div></div>' +
      '<div class="tt-legend">' +
      ['pending', 'approved', 'in_use', 'cancel_requested'].map(function (s) {
        return '<i class="tt-dot ' + CLS[s] + '"></i>' + esc(statusName(s));
      }).join("") +
      (mode === "user" ? '<span class="tt-private">' + esc(g.t ? g.t("tt.hintUser") : "") + '</span>' : '') +
      '</div></div>';

    if (opts.onClick) {
      el.querySelectorAll(".tt-block").forEach(function (b) {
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
