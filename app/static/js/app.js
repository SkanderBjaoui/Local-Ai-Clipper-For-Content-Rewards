/* ClipForge front-end: theme, toasts, dialogs, polling, charts. No dependencies. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrf = ($('meta[name="csrf-token"]') || {}).content || "";

  function toast(msg, kind) {
    var box = $("#toasts"); if (!box) return;
    var el = document.createElement("div");
    el.className = "toast " + (kind || "info"); el.setAttribute("role", "status"); el.textContent = msg;
    box.appendChild(el);
    setTimeout(function () { el.remove(); }, kind === "error" ? 9000 : 5000);
  }
  function api(url, opts) {
    opts = opts || {}; opts.headers = Object.assign({ "Accept": "application/json", "X-CSRF-Token": csrf }, opts.headers || {});
    opts.credentials = "same-origin";
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error(data.detail || ("Request failed (" + r.status + ")"));
        return data;
      });
    });
  }

  // flashed server messages -> toasts
  $$("[data-flash]").forEach(function (el) { toast(el.textContent, el.dataset.flash); });

  // theme toggle
  var tt = $("#theme-toggle");
  if (tt) tt.addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch (e) {}
    if (window.__redrawCharts) window.__redrawCharts();
  });

  // dialogs
  $$("[data-open-dialog]").forEach(function (b) {
    b.addEventListener("click", function () { var d = document.getElementById(b.dataset.openDialog); if (d && d.showModal) d.showModal(); });
  });
  $$("[data-close-dialog]").forEach(function (b) {
    b.addEventListener("click", function () { b.closest("dialog").close(); });
  });
  $$("dialog").forEach(function (d) {
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
  });

  // confirm-before-submit forms
  var confirmDlg = $("#confirm-dialog"), pendingForm = null;
  $$("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (f.dataset.confirmed) return;
      e.preventDefault(); pendingForm = f;
      $("#confirm-text").textContent = f.dataset.confirm;
      confirmDlg.showModal();
    });
  });
  var ok = $("#confirm-ok");
  if (ok) ok.addEventListener("click", function () {
    confirmDlg.close(); if (pendingForm) { pendingForm.dataset.confirmed = "1"; pendingForm.submit(); }
  });

  // prevent double-submit
  $$("form:not([data-confirm])").forEach(function (f) {
    f.addEventListener("submit", function () {
      $$('button[type=submit]', f).forEach(function (b) { setTimeout(function () { b.disabled = true; }, 0); });
    });
  });

  // new project form
  var npf = $("#new-project-form");
  if (npf) {
    var minI = $("[name=min_len]", npf), maxI = $("[name=max_len]", npf);
    $$("input[type=range]", npf).forEach(function (r) {
      var out = $("#" + r.dataset.out); var upd = function () { out.textContent = r.value; }; r.addEventListener("input", upd); upd();
    });
    var musicBox = $("[name=music]", npf), musicSel = $("#music-select");
    if (musicBox && musicSel) musicBox.addEventListener("change", function () { musicSel.classList.toggle("hidden", !musicBox.checked); });
    var srcYt = $("#np-src-youtube"), srcFile = $("#np-src-file"), urlI = $("#np-url"), fileI = $("#np-file");
    function syncSource() {
      var file = ($("[name=source]:checked", npf) || {}).value === "file";
      srcYt.classList.toggle("hidden", file); srcFile.classList.toggle("hidden", !file);
      urlI.required = !file; fileI.required = file;
    }
    $$("[name=source]", npf).forEach(function (r) { r.addEventListener("change", syncSource); });
    syncSource();
    function upload(file, options, btn) {
      return new Promise(function (resolve, reject) {
        var x = new XMLHttpRequest(), form = new FormData();
        form.append("file", file); form.append("options", JSON.stringify(options));
        x.open("POST", "/api/projects/upload");
        x.setRequestHeader("X-CSRF-Token", csrf); x.setRequestHeader("Accept", "application/json");
        x.upload.onprogress = function (ev) { if (ev.lengthComputable) btn.textContent = "Uploading " + Math.round(100 * ev.loaded / ev.total) + "%"; };
        x.upload.onload = function () { btn.textContent = "Checking file..."; };
        x.onerror = function () { reject(new Error("Upload failed. Check your connection and try again.")); };
        x.onload = function () {
          var d = {}; try { d = JSON.parse(x.responseText); } catch (err) {}
          if (x.status >= 200 && x.status < 300) resolve(d);
          else reject(new Error(typeof d.detail === "string" ? d.detail : "Upload failed (" + x.status + ")"));
        };
        x.send(form);
      });
    }
    npf.addEventListener("submit", function (e) {
      e.preventDefault();
      var fd = new FormData(npf), btn = $("button[type=submit]", npf);
      var isFile = fd.get("source") === "file";
      var body = {
        url: fd.get("url"), title: fd.get("title") || "", platform: fd.get("platform"),
        num_clips: +fd.get("num_clips"), min_len: +fd.get("min_len"), max_len: +fd.get("max_len"),
        subtitle_style: fd.get("subtitle_style"), subtitles: !!fd.get("subtitles"), music: !!fd.get("music"),
        music_track: fd.get("music_track") || null, language: (fd.get("language") || "auto"),
        reframe: fd.get("reframe"), delete_source: !!fd.get("delete_source")
      };
      if (body.max_len < body.min_len) { toast("Maximum length must be at least the minimum length.", "error"); return; }
      var chosen = fileI.files && fileI.files[0];
      if (isFile && !chosen) { toast("Choose a video file first.", "error"); return; }
      btn.disabled = true; btn.textContent = "Starting...";
      var req;
      if (isFile) { delete body.url; req = upload(chosen, body, btn); }
      else req = api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      req
        .then(function (d) { window.location = d.url; })
        .catch(function (err) { toast(err.message, "error"); btn.disabled = false; btn.textContent = "Create project"; });
    });
  }

  // live status polling (project cards, detail page, clip viewer)
  var ACTIVE = ["queued", "downloading", "transcribing", "analyzing", "rendering"];
  var cards = $$("[data-project-id]");
  function pollList() {
    api("/api/projects").then(function (list) {
      var any = false;
      list.forEach(function (p) {
        var card = document.querySelector('[data-project-id="' + p.id + '"]'); if (!card) return;
        var was = card.dataset.status;
        if (ACTIVE.indexOf(p.status) >= 0) any = true;
        if (was !== p.status) {
          if (ACTIVE.indexOf(was) >= 0 && (p.status === "completed" || p.status === "failed")) {
            toast((p.title || "Project") + (p.status === "completed" ? " finished" : " failed"), p.status === "completed" ? "success" : "error");
          }
          card.dataset.status = p.status;
          var b = $(".badge", card); if (b) { b.className = "badge " + p.status; b.textContent = p.status; }
        }
        var bar = $(".bar > span", card); if (bar) bar.style.width = p.progress + "%";
        var pct = $(".pct", card); if (pct) pct.textContent = p.progress + "%";
      });
      if (any) setTimeout(pollList, 3000);
    }).catch(function () { setTimeout(pollList, 8000); });
  }
  if (cards.some(function (c) { return ACTIVE.indexOf(c.dataset.status) >= 0; })) setTimeout(pollList, 2000);

  var pd = $("[data-detail-project]");
  if (pd && ACTIVE.indexOf(pd.dataset.status) >= 0) {
    (function tick() {
      api("/api/projects/" + pd.dataset.detailProject).then(function (p) {
        var bar = $("#detail-bar span"); if (bar) bar.style.width = p.progress + "%";
        var pct = $("#detail-pct"); if (pct) pct.textContent = p.progress + "%";
        if (p.status !== pd.dataset.status || (p.clips_ready !== +pd.dataset.clips && p.status === "rendering")) {
          window.location.reload();
        } else setTimeout(tick, 3000);
      }).catch(function () { setTimeout(tick, 8000); });
    })();
  }
  var cv = $("[data-clip-id][data-clip-status='rendering']");
  if (cv) (function tick() {
    api("/api/clips/" + cv.dataset.clipId).then(function (c) {
      if (c.status !== "rendering") window.location.reload(); else setTimeout(tick, 2500);
    }).catch(function () { setTimeout(tick, 6000); });
  })();

  // transcript search
  var ts = $("#transcript-search");
  if (ts) ts.addEventListener("input", function () {
    var q = ts.value.trim().toLowerCase(), n = 0;
    $$(".seg").forEach(function (s) {
      var span = $(".tx", s), raw = span.dataset.raw, hit = !q || raw.toLowerCase().indexOf(q) >= 0;
      s.classList.toggle("hidden", !hit); if (hit && q) n++;
      if (hit && q) {
        var i = raw.toLowerCase().indexOf(q);
        span.textContent = ""; span.append(raw.slice(0, i));
        var m = document.createElement("mark"); m.textContent = raw.slice(i, i + q.length); span.append(m, raw.slice(i + q.length));
      } else span.textContent = raw;
    });
    var c = $("#transcript-count"); if (c) c.textContent = q ? n + " match(es)" : "";
  });

  // skeleton -> image fade-in
  $$("img[data-skeleton]").forEach(function (img) {
    var done = function () { img.parentNode.classList.remove("skeleton"); };
    if (img.complete) done(); else { img.addEventListener("load", done); img.addEventListener("error", done); }
  });

  // minimal canvas charts
  function css(v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim(); }
  function barChart(canvas, labels, values) {
    var dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr;
    var c = canvas.getContext("2d"); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
    var max = Math.max.apply(null, values.concat([1])), padB = 24, padT = 14, n = values.length, bw = (w - 10) / n;
    c.font = "11px system-ui"; c.fillStyle = css("--muted"); c.textAlign = "center";
    values.forEach(function (v, i) {
      var bh = (h - padB - padT) * v / max, x = 5 + i * bw + bw * 0.15, y = h - padB - bh;
      c.fillStyle = css("--primary"); c.beginPath();
      if (c.roundRect) c.roundRect(x, y, bw * 0.7, Math.max(bh, 1), 4); else c.rect(x, y, bw * 0.7, Math.max(bh, 1));
      c.fill();
      c.fillStyle = css("--muted");
      if (v) c.fillText(v, x + bw * 0.35, y - 3);
      if (n <= 16 || i % 2 === 0) c.fillText(labels[i], x + bw * 0.35, h - 7);
    });
  }
  function hbar(canvas, labels, values) {
    var dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr;
    var c = canvas.getContext("2d"); c.scale(dpr, dpr); c.clearRect(0, 0, w, h);
    if (!values.length) { c.fillStyle = css("--muted"); c.font = "13px system-ui"; c.fillText("No data yet", 8, 24); return; }
    var max = Math.max.apply(null, values.concat([1])), rowH = Math.min(30, h / values.length), lw = 90;
    c.font = "12px system-ui";
    values.forEach(function (v, i) {
      var y = i * rowH + 4;
      c.fillStyle = css("--muted"); c.textAlign = "right"; c.fillText(labels[i].slice(0, 14), lw - 8, y + rowH / 2 + 2);
      c.fillStyle = css("--primary"); c.fillRect(lw, y, (w - lw - 50) * v / max, rowH - 8);
      c.fillStyle = css("--text"); c.textAlign = "left"; c.fillText(v, lw + (w - lw - 50) * v / max + 6, y + rowH / 2 + 2);
    });
  }
  var dataEl = $("#chart-data");
  if (dataEl) {
    var D = JSON.parse(dataEl.textContent);
    window.__redrawCharts = function () {
      var m = { "chart-projects": D.projects_per_day, "chart-clips": D.clips_per_day };
      Object.keys(m).forEach(function (id) { var cv = document.getElementById(id); if (cv) barChart(cv, m[id].labels, m[id].values); });
      var j = document.getElementById("chart-jobs"); if (j) hbar(j, D.jobs_by_status.map(function (r) { return r.label; }), D.jobs_by_status.map(function (r) { return r.value; }));
      var s = document.getElementById("chart-storage"); if (s) hbar(s, D.storage_per_user.map(function (r) { return r.label; }), D.storage_per_user.map(function (r) { return r.value; }));
    };
    window.__redrawCharts(); window.addEventListener("resize", window.__redrawCharts);
  }

  // admin: edit-user dialog
  $$("[data-edit-user]").forEach(function (b) {
    b.addEventListener("click", function () {
      var d = b.dataset, f = $("#edit-user-form");
      f.action = "/admin/users/" + d.editUser + "/edit";
      $("#eu-name").textContent = d.name; $("[name=role]", f).value = d.role;
      $("[name=is_active]", f).checked = d.active === "1"; $("[name=storage_quota_mb]", f).value = d.quota;
      $("[name=new_password]", f).value = ""; $("#edit-user-dialog").showModal();
    });
  });
})();
