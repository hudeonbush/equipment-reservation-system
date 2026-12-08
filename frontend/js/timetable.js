/* 预约时间表（周视图）——用户端与管理端共用
 * 用法：Timetable.render(container, rows, { mode:'user'|'admin', weekStart:Date, onClick:fn })
 * rows 来自 /api/equipment/{id}/schedule：含 start_time/end_time/status/user_name/...
 * 用户端姓名已由后端脱敏（张*），本人预约带 mine=true；管理端为完整身份。
 */
(function (g) {
  "use strict";
  var H0 = 7, H1 = 24; // 展示 07:00 - 24:00
  var STEP = 30; // 预约最小时间块：30 分钟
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
      var top = ((h - H0) * 60 / SPAN) * 100;
      var pos = h === H0 ? 'top:7px;transform:none' : (h === H1 ? 'top:auto;bottom:0;transform:none' : 'top:' + top + '%');
      axis += '<div class="tt-h" style="' + pos + '">' + pad(h) + ':00</div>';
    }
    axis += '</div>';

    var cols = days.map(function (d, idx) {
      var lines = "";
      for (var hh = H0; hh < H1; hh++) {
        var band = (hh - H0) % 2 === 1 ? " odd" : "";
        lines += '<div class="tt-band' + band + '" style="top:' + (((hh - H0) * 60 / SPAN) * 100) +
          '%;height:' + ((60 / SPAN) * 100) + '%"></div>';
      }
      for (var half = H0 * 60 + 30; half < H1 * 60; half += 60) {
        lines += '<div class="tt-half" style="top:' + (((half - H0 * 60) / SPAN) * 100) + '%"></div>';
      }
      var slots = "";
      if (opts.onSlotClick || opts.onSlotRange) {
        for (var m = H0 * 60; m < H1 * 60; m += STEP) {
          var sh = Math.floor(m / 60), sm = m % 60;
          var slotStart = new Date(d.getFullYear(), d.getMonth(), d.getDate(), sh, sm, 0);
          var past = slotStart.getTime() <= Date.now();
          slots += '<div class="tt-slot' + (past ? " past" : "") + '" data-day="' + ymd(d) +
            '" data-minute="' + m + '" style="top:' + (((m - H0 * 60) / SPAN) * 100) +
            '%;height:' + ((STEP / SPAN) * 100) + '%"></div>';
        }
      }
      var blocks = "";
      (rows || []).forEach(function (r) {
        var s = parse(r.start_time), e = parse(r.end_time);
        var sameDay = ymd(s) === ymd(d);
        var endsAtMidnight = e.getHours() === 0 && e.getMinutes() === 0;
        var spansMidnight = !endsAtMidnight && ymd(s) !== ymd(e) && ymd(d) > ymd(s) && ymd(d) <= ymd(e);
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

    var weekEnd = new Date(week.getTime() + 6 * 86400000);
    var nav = "";
    if (opts.onWeekNav) {
      var zh = !(g.getLang && g.getLang() === "en");
      nav = '<div class="tt-nav">' +
        '<button type="button" class="tt-nav-btn" data-nav="-1" title="' + (zh ? "上一周" : "Previous week") + '">‹</button>' +
        '<span class="tt-range">' + (week.getMonth() + 1) + '/' + week.getDate() + ' – ' +
        (weekEnd.getMonth() + 1) + '/' + weekEnd.getDate() + '</span>' +
        '<button type="button" class="tt-nav-btn" data-nav="1" title="' + (zh ? "下一周" : "Next week") + '">›</button>' +
        '<button type="button" class="tt-nav-today" data-nav="0">' + (zh ? "本周" : "This week") + '</button>' +
        '</div>';
    }

    el.innerHTML = '<div class="tt">' + nav +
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

    if (opts.onWeekNav) {
      el.querySelectorAll(".tt-nav-btn, .tt-nav-today").forEach(function (b) {
        b.addEventListener("click", function () {
          var d = Number(b.getAttribute("data-nav"));
          var base = d === 0 ? weekStartOf(new Date()) : new Date(week.getTime() + d * 7 * 86400000);
          opts.onWeekNav(base);
        });
      });
    }
    if (opts.onSlotClick || opts.onSlotRange) {
      var drag = null, dragEndedAt = 0;

      function clearSel() {
        el.querySelectorAll(".tt-slot.sel").forEach(function (x) { x.classList.remove("sel"); });
      }

      function paint(day, a, b) {
        el.querySelectorAll('.tt-slot[data-day="' + day + '"]').forEach(function (x) {
          var m = Number(x.getAttribute("data-minute"));
          x.classList.toggle("sel", m >= a && m < b && !x.classList.contains("past"));
        });
      }

      function emit(day, a, b) {
        if (opts.onSlotRange) opts.onSlotRange(day, a, b);
        else if (opts.onSlotClick) opts.onSlotClick(day, a);
      }

      el.querySelectorAll(".tt-slot:not(.past)").forEach(function (s) {
        s.addEventListener("pointerdown", function (ev) {
          if (ev.pointerType === "touch" || ev.button !== 0) return;
          ev.preventDefault();
          var day = s.getAttribute("data-day");
          var minute = Number(s.getAttribute("data-minute"));
          drag = { day: day, anchor: minute, current: minute, moved: false };
          clearSel();
          s.classList.add("sel");

          function onMove(e) {
            if (!drag) return;
            var t = document.elementFromPoint(e.clientX, e.clientY);
            var slot = t && t.closest ? t.closest(".tt-slot") : null;
            if (!slot || slot.getAttribute("data-day") !== drag.day || slot.classList.contains("past")) return;
            var m = Number(slot.getAttribute("data-minute"));
            drag.current = m;
            drag.moved = m !== drag.anchor;
            paint(drag.day, Math.min(drag.anchor, m), Math.max(drag.anchor, m) + STEP);
          }

          function onUp() {
            document.removeEventListener("pointermove", onMove);
            document.removeEventListener("pointerup", onUp);
            if (!drag) return;
            var a = Math.min(drag.anchor, drag.current);
            var b = Math.max(drag.anchor, drag.current) + STEP;
            if (!drag.moved) emit(drag.day, a, a + STEP);
            else emit(drag.day, a, b);
            dragEndedAt = Date.now();
            drag = null;
          }

          document.addEventListener("pointermove", onMove);
          document.addEventListener("pointerup", onUp);
        });

        s.addEventListener("click", function () {
          if (Date.now() - dragEndedAt < 300) return;
          var day = s.getAttribute("data-day");
          var minute = Number(s.getAttribute("data-minute"));
          clearSel();
          s.classList.add("sel");
          emit(day, minute, minute + STEP);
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
