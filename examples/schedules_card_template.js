if (!window.__rbEd || window.__rbEd.v !== 21) {
  const H = () => document.querySelector('home-assistant').hass;
  // The card's entity is the robot's Schedules sensor; the map is the image
  // entity of the same device (or variables.map_entity).
  const SENS = (entity && entity.entity_id) || 'sensor.conga_schedules';
  const devOf = id => ((H().entities || {})[id] || {}).device_id;
  const MAPE = (variables && variables.map_entity)
    || Object.keys(H().entities || {}).find(id => id.startsWith('image.') && devOf(id) && devOf(id) === devOf(SENS))
    || 'image.conga_map';
  // Voice selector: the select entity of the same device that offers "Silencio".
  const VOICEE = () => (variables && variables.voice_entity)
    || Object.keys(H().entities || {}).find(id => id.startsWith('select.') && devOf(id) && devOf(id) === devOf(SENS) && ((H().states[id] || {}).attributes || {}).options && H().states[id].attributes.options.includes('Silencio'));
  const VOICES = [['Personalizada', 'mdi:account-voice'], ['Inglés', 'mdi:alpha-e-circle-outline'], ['Mandarín', 'mdi:alpha-m-circle-outline'], ['Solo pitido', 'mdi:bell-ring-outline'], ['Silencio', 'mdi:volume-off']];
  const ORD = ['lun', 'mar', 'mie', 'jue', 'vie', 'sab', 'dom'];
  const DN = { lun: 'L', mar: 'M', mie: 'X', jue: 'J', vie: 'V', sab: 'S', dom: 'D' };
  const FAN = [['Apagado', 'mdi:fan-off'], ['Eco', 'mdi:leaf'], ['Normal', 'mdi:fan'], ['Turbo', 'mdi:fan-plus']];
  const WAT = [['Apagado', 'mdi:water-off', 10], ['Bajo', 'mdi:water-outline', 11], ['Medio', 'mdi:water', 12], ['Alto', 'mdi:waves', 13]];
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const attrs = () => (H().states[SENS] || { attributes: {} }).attributes;
  const mapA = () => (H().states[MAPE] || { attributes: {} }).attributes;
  const MAT = [[1, 'Suave'], [2, 'Baldosa'], [3, 'Madera'], [4, 'Alfombra']];
  // Affine transform metres <-> image pixels from the 3 calibration points.
  const affine = cal => {
    if (!cal || cal.length < 3) return null;
    const [a, b, c] = cal;
    const x1 = a.vacuum.x, y1 = a.vacuum.y, x2 = b.vacuum.x, y2 = b.vacuum.y, x3 = c.vacuum.x, y3 = c.vacuum.y;
    const det = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1);
    if (!det) return null;
    const solve = (u1, u2, u3) => { const p = ((u2 - u1) * (y3 - y1) - (u3 - u1) * (y2 - y1)) / det; const q = ((x2 - x1) * (u3 - u1) - (x3 - x1) * (u2 - u1)) / det; return [p, q, u1 - p * x1 - q * y1]; };
    const X = solve(a.map.x, b.map.x, c.map.x), Y = solve(a.map.y, b.map.y, c.map.y);
    const toPx = (mx, my) => [X[0] * mx + X[1] * my + X[2], Y[0] * mx + Y[1] * my + Y[2]];
    const d2 = X[0] * Y[1] - X[1] * Y[0];
    const toM = (px, py) => { const u = px - X[2], v = py - Y[2]; return [(Y[1] * u - X[1] * v) / d2, (-Y[0] * u + X[0] * v) / d2]; };
    return { toPx, toM };
  };
  const ed = {
    v: 21, tab: 'plans', sel: -1, draft: null, roomSel: [], twiceNow: false, opts: null, msg: '', el: null,
    host: null,
    area() {
      // Over the right column of the dashboard, but always inside the screen.
      const W = innerWidth, Hh = innerHeight, M = 8;
      let a = null, n = this.host;
      for (let i = 0; i < 60 && n; i++) {
        n = n.parentNode || n.host;
        if (n && n.tagName && /HUI-(GRID-)?SECTION$/.test(n.tagName)) {
          const r = n.getBoundingClientRect();
          if (r.width > 300 && r.width < W) { a = { l: r.left, t: r.top + 78 }; break; }
        }
      }
      if (!a || W < 900) a = { l: M, t: M };
      const l = Math.max(M, Math.min(a.l, W - 320)), t = Math.max(M, Math.min(a.t, Hh - 300));
      return { l, t, w: W - l - M, h: Hh - t - M };
    },
    blank() {
      const rooms = attrs().rooms || [];
      return { name: 'Nuevo horario', enable: true, time: '10:00', days: ['lun', 'mar', 'mie', 'jue', 'vie'], rooms: [], fan: 2, water: 10, twice: false, _rooms: rooms.length };
    },
    open(tab, idx) {
      this.tab = tab || 'plans';
      const plans = attrs().plans || [];
      if (this.tab === 'plans') this.pick(idx == null ? (plans.length ? 0 : -1) : idx, true);
      this.opts = Object.assign({}, attrs().options || {});
      this.roomSel = []; this.msg = '';
      this.mtool = null; this.mpts = []; this.mroom = null; this.mergeSel = []; this.delRoom = null; this.confirm = null; this.mz = { s: 1, x: 0, y: 0 }; this.edit = null; this.delAsk = null;
      if (!this.el) {
        this.el = document.createElement('div');
        this.el.id = '__rbEditor';
        document.body.appendChild(this.el);
      }
      if (!this._onResize) { this._onResize = () => { if (this.el) this.place(); }; addEventListener('resize', this._onResize); }
      this.place();
      this.render();
      if (!this._tick) this._tick = setInterval(() => this.refresh(), 2000);
    },
    refresh() {
      if (!this.el) { clearInterval(this._tick); this._tick = null; return; }
      const st = H().states[MAPE], key = (st ? st.state : '') + '#' + ((H().states[SENS] || {}).last_updated || '');
      if (key === this._seen) return;
      this._seen = key;
      // Don't redraw under the user's finger or while typing.
      const typing = this.el.contains(document.activeElement) && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
      if (this.busy || typing || this._g || (this.mtool && this.mpts.length)) return;
      this.render();
    },
    place() {
      const a = this.area();
      this.narrow = a.w < 900;
      this.el.style.cssText = `position:fixed;box-sizing:border-box;left:${a.l}px;top:${a.t}px;width:${a.w}px;height:${a.h}px;max-width:calc(100vw - 16px);max-height:calc(100vh - 16px);z-index:20;--primary-text-color:#e1e1e1;--secondary-text-color:#9e9e9e;--card-background-color:#1c1c1c;background:#1c1c1c;border:1px solid rgba(255,255,255,.08);border-radius:20px;box-shadow:0 10px 40px rgba(0,0,0,.6);color:#e1e1e1;font-family:Roboto,Noto,sans-serif;overflow:hidden;display:flex;flex-direction:column`;
    },
    close() { if (this.el) { this.el.remove(); this.el = null; } },
    pick(i, silent) {
      const plans = attrs().plans || [];
      this.sel = i;
      this.draft = i >= 0 && plans[i] ? JSON.parse(JSON.stringify(plans[i])) : this.blank();
      this.msg = '';
      if (!silent) this.render();
    },
    set(k, v) { this.draft[k] = v; this.render(); },
    toggleDay(d) { const s = new Set(this.draft.days); s.has(d) ? s.delete(d) : s.add(d); this.draft.days = ORD.filter(x => s.has(x)); this.render(); },
    toggleRoom(id) {
      if (id === 'all') { this.draft.rooms = []; } else { const s = new Set(this.draft.rooms); s.has(id) ? s.delete(id) : s.add(id); this.draft.rooms = [...s]; }
      this.render();
    },
    step(part, d) {
      let [h, m] = this.draft.time.split(':').map(Number);
      if (part === 'h') h = (h + d + 24) % 24; else { m = m + d * 5; if (m >= 60) { m = 0; } if (m < 0) { m = 55; } }
      this.draft.time = String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0');
      this.render();
    },
    optStep(k, part, d) {
      let [h, m] = String(this.opts[k] || '00:00').split(':').map(Number);
      if (part === 'h') h = (h + d + 24) % 24; else { m = (m + d * 15 + 60) % 60; }
      this.opts[k] = String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0');
      this.render();
    },
    async setVoice(opt) {
      const id = VOICEE(); if (!id) { this.msg = '⚠️ No encuentro el selector de voz'; this.render(); return; }
      this.msg = 'Cambiando la voz…'; this.render();
      try {
        await Promise.race([H().callService('select', 'select_option', { entity_id: id, option: opt }), new Promise((_, rej) => setTimeout(() => rej(new Error('El robot no responde.')), 30000))]);
        this.msg = '✔ Voz: ' + ((variables && variables.voice_custom_label && opt === 'Personalizada') ? variables.voice_custom_label : opt);
      } catch (e) { this.msg = '⚠️ ' + (e.message || e); }
      this.render();
    },
    async callSvc(svc, data, ok) {
      this.msg = 'Guardando…'; this.busy = true; this.render();
      let done = false;
      try {
        // Never hang on "Guardando…" (Home Assistant restarting, connection lost…).
        await Promise.race([
          H().callService('cecotec_conga', svc, data),
          new Promise((_, rej) => setTimeout(() => rej(new Error('Home Assistant no responde. Espera un momento y vuelve a intentarlo.')), 20000)),
        ]);
        this.msg = ok; done = true;
      } catch (e) { this.msg = '⚠️ ' + (e && e.message ? e.message : (e && e.error && e.error.message) || 'Error'); }
      this.busy = false;
      setTimeout(() => this.render(), 300);
      return done;
    },
    clean(p) { const c = Object.assign({}, p); delete c._rooms; return c; },
    async save() {
      const name = (this.el.querySelector('#rbName') || {}).value;
      if (name != null) this.draft.name = name.trim() || 'Horario';
      if (!this.draft.days.length) { this.msg = '⚠️ Elige al menos un día'; this.render(); return; }
      const plans = (attrs().plans || []).map(p => this.clean(p));
      const d = this.clean(this.draft);
      if (this.sel >= 0 && this.sel < plans.length) plans[this.sel] = d; else { plans.push(d); this.sel = plans.length - 1; }
      await this.callSvc('set_schedules', { plans }, '✔ Guardado en Home Assistant; copiándolo al robot…');
    },
    async remove() {
      if (this.sel < 0) return;
      const plans = (attrs().plans || []).map(p => this.clean(p)).filter((_, i) => i !== this.sel);
      await this.callSvc('set_schedules', { plans }, '✔ Horario borrado');
      this.pick(plans.length ? 0 : -1, true); this.render();
    },
    async toggleEnable(i) {
      const plans = (attrs().plans || []).map(p => this.clean(p));
      plans[i].enable = !plans[i].enable;
      if (this.sel === i && this.draft) this.draft.enable = plans[i].enable;
      await this.callSvc('set_schedules', { plans }, plans[i].enable ? '✔ Horario activado' : '✔ Horario desactivado');
    },
    toggleRoomNow(id) { const s = new Set(this.roomSel); s.has(id) ? s.delete(id) : s.add(id); this.roomSel = [...s]; this.render(); },
    async cleanNow() {
      if (!this.roomSel.length) { this.msg = '⚠️ Elige alguna habitación'; this.render(); return; }
      await this.callSvc('clean_rooms', { rooms: this.roomSel, twice: !!this.twiceNow }, '✔ Rufus va a limpiar las habitaciones elegidas');
    },
    async saveOpts() {
      const o = this.opts;
      await this.callSvc('set_cleaning_options', { twice: !!o.twice, carpet_turbo: !!o.carpet_turbo, quiet: !!o.quiet, quiet_start: o.quiet_start, quiet_end: o.quiet_end }, '✔ Opciones guardadas en Home Assistant y en el robot');
    },
    chip(label, icon, on, act, color, extra) {
      return `<div onpointerup="${act}" style="cursor:pointer;flex:1;min-width:0;height:${extra || 56}px;border-radius:14px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;font-size:13px;font-weight:600;background:${on ? color : 'rgba(255,255,255,.06)'};color:${on ? '#fff' : 'var(--primary-text-color)'};border:1px solid ${on ? color : 'transparent'}">${icon ? `<ha-icon icon="${icon}" style="--mdc-icon-size:20px;color:${on ? '#fff' : color}"></ha-icon>` : ''}${esc(label)}</div>`;
    },
    toggle(label, icon, on, act) {
      return `<div onpointerup="${act}" style="cursor:pointer;display:flex;align-items:center;gap:12px;padding:12px 14px;border-radius:14px;background:rgba(255,255,255,.05)"><ha-icon icon="${icon}" style="--mdc-icon-size:22px;color:${on ? '#4f8fd6' : 'var(--secondary-text-color)'}"></ha-icon><span style="flex:1;font-size:15px;font-weight:600">${esc(label)}</span><span style="width:46px;height:26px;border-radius:13px;background:${on ? '#4f8fd6' : 'rgba(255,255,255,.18)'};position:relative;flex:none"><span style="position:absolute;top:3px;left:${on ? 23 : 3}px;width:20px;height:20px;border-radius:50%;background:#fff"></span></span></div>`;
    },
    stepper(value, actH, actM) {
      const b = (t, a) => `<div onpointerup="${a}" style="cursor:pointer;width:44px;height:30px;border-radius:9px;background:rgba(255,255,255,.08);display:flex;align-items:center;justify-content:center"><ha-icon icon="mdi:chevron-${t}" style="--mdc-icon-size:22px"></ha-icon></div>`;
      const [h, m] = value.split(':');
      const col = (v, up, dn) => `<div style="display:flex;flex-direction:column;align-items:center;gap:4px">${b('up', up)}<div style="font-size:34px;font-weight:800;line-height:1">${v}</div>${b('down', dn)}</div>`;
      return `<div style="display:flex;align-items:center;gap:6px">${col(h, actH + '(1)', actH + '(-1)')}<div style="font-size:30px;font-weight:800">:</div>${col(m, actM + '(1)', actM + '(-1)')}</div>`;
    },
    mapTool(t) { this.mtool = this.mtool === t ? null : t; this.mpts = []; this.edit = null; this.msg = ''; this.render(); },
    // ---- zoom and pan of the map: pinch, two-finger drag, wheel, buttons
    zclamp(z, vp) {
      const w = vp.clientWidth, h = vp.clientHeight;
      z.s = Math.min(8, Math.max(1, z.s));
      z.x = Math.min(0, Math.max(w - w * z.s, z.x));
      z.y = Math.min(0, Math.max(h - h * z.s, z.y));
      return z;
    },
    zapply() {
      const vp = this.el && this.el.querySelector('#rbMapVp'), inner = vp && vp.querySelector('#rbMapIn');
      if (!inner) return;
      const z = this.zclamp(this.mz, vp);
      inner.style.transform = `translate(${z.x}px,${z.y}px) scale(${z.s})`;
      const lab = vp.querySelector('#rbZoomLbl'); if (lab) lab.textContent = z.s > 1.01 ? z.s.toFixed(1) + '×' : '';
    },
    zoomBy(f, cx, cy) {
      const vp = this.el && this.el.querySelector('#rbMapVp'); if (!vp) return;
      const z = this.mz, r = vp.getBoundingClientRect();
      const px = cx == null ? r.width / 2 : cx - r.left, py = cy == null ? r.height / 2 : cy - r.top;
      const ns = Math.min(8, Math.max(1, z.s * f));
      z.x = px - (px - z.x) * ns / z.s; z.y = py - (py - z.y) * ns / z.s; z.s = ns;
      this.zapply();
    },
    zreset() { this.mz = { s: 1, x: 0, y: 0 }; this.zapply(); },
    pz(ev) {
      const vp = ev.currentTarget, r = vp.getBoundingClientRect();
      const P = this._ptr || (this._ptr = new Map());
      const pt = { x: ev.clientX - r.left, y: ev.clientY - r.top };
      if (ev.type === 'pointerdown') {
        try { vp.setPointerCapture(ev.pointerId); } catch (e) { }
        P.set(ev.pointerId, pt);
        if (P.size === 1) {
          this._g = { multi: false, moved: false, start: pt, base: Object.assign({}, this.mz) };
          const h = this.edit && this.editHit(ev.clientX, ev.clientY);
          if (h) { this._g.handle = h; this._g.m0 = this.toMetres(ev.clientX, ev.clientY); this._g.eb = { a: this.edit.a.slice(), b: this.edit.b.slice() }; }
        }
        else if (P.size === 2 && this._g) {
          const [a, b] = [...P.values()];
          this._g.multi = true; this._g.handle = null;
          this._g.d0 = Math.hypot(a.x - b.x, a.y - b.y) || 1;
          this._g.m0 = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
          this._g.base = Object.assign({}, this.mz);
        }
        return;
      }
      if (!P.has(ev.pointerId) || !this._g) return;
      if (ev.type === 'pointermove') {
        P.set(ev.pointerId, pt);
        const g = this._g, z = this.mz;
        if (P.size >= 2 && g.multi) {
          const [a, b] = [...P.values()];
          const d = Math.hypot(a.x - b.x, a.y - b.y) || 1, m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
          const ns = Math.min(8, Math.max(1, g.base.s * d / g.d0));
          // the map point that was under the fingers stays under them
          const cx = (g.m0.x - g.base.x) / g.base.s, cy = (g.m0.y - g.base.y) / g.base.s;
          z.s = ns; z.x = m.x - cx * ns; z.y = m.y - cy * ns;
          this.zapply();
        } else if (P.size === 1 && !g.multi) {
          const dx = pt.x - g.start.x, dy = pt.y - g.start.y;
          if (Math.hypot(dx, dy) > 10) g.moved = true;
          if (g.handle) { const m = this.toMetres(ev.clientX, ev.clientY); if (m) this.editDrag(g.handle, m, g.m0, g.eb); g.moved = true; }
          else if (g.moved && z.s > 1.01) { z.x = g.base.x + dx; z.y = g.base.y + dy; this.zapply(); }
        }
        return;
      }
      // pointerup / pointercancel
      P.delete(ev.pointerId);
      const g = this._g;
      if (P.size === 0) {
        this._g = null;
        if (g && g.multi) this.redrawShapes();
        if (ev.type === 'pointerup' && g && !g.multi && !g.moved) this.mapTap(ev);
      } else if (g && g.multi) {
        // one finger left after a pinch: keep it from becoming a tap
        const [rest] = [...P.values()];
        g.multi = true; g.start = rest; g.base = Object.assign({}, this.mz);
      }
    },
    pzWheel(ev) { ev.preventDefault(); this.zoomBy(Math.exp(-ev.deltaY * 0.0015), ev.clientX, ev.clientY); },
    toMetres(cx, cy) {
      const svg = this.el && this.el.querySelector('#rbMapIn svg'); if (!svg) return null;
      const r = svg.getBoundingClientRect(), A = mapA();
      const tf = affine(A.calibration_points); if (!tf) return null;
      return tf.toM((cx - r.left) / r.width * A.width, (cy - r.top) / r.height * A.height);
    },
    toScreen(m) {
      const svg = this.el && this.el.querySelector('#rbMapIn svg'); if (!svg) return null;
      const r = svg.getBoundingClientRect(), A = mapA();
      const tf = affine(A.calibration_points); if (!tf) return null;
      const [px, py] = tf.toPx(m[0], m[1]);
      return [r.left + px / A.width * r.width, r.top + py / A.height * r.height];
    },
    mapTap(ev) {
      const m = this.toMetres(ev.clientX, ev.clientY); if (!m) return;
      if (!this.mtool) {
        if (this.edit) return;
        // tapping a wall or zone opens it for editing
        const zs = this.curZones();
        for (let i = zs.length - 1; i >= 0; i--) {
          const e = this.zoneGeom(zs[i]);
          const hit = e.wall ? this.segDist(m, e.a, e.b) < 0.25
            : m[0] >= Math.min(e.a[0], e.b[0]) - 0.1 && m[0] <= Math.max(e.a[0], e.b[0]) + 0.1 && m[1] >= Math.min(e.a[1], e.b[1]) - 0.1 && m[1] <= Math.max(e.a[1], e.b[1]) + 0.1;
          if (hit) { this.startEdit(i); return; }
        }
        return;
      }
      this.mpts = this.mtool === 'empty' ? [m] : this.mpts.length >= 2 ? [m] : [...this.mpts, m];
      this.render();
    },
    async goEmpty() { await this.callSvc('go_to_empty_point', {}, '✔ Rufus va al punto de vaciado. Cuando lo vacíes, pulsa «Ya lo he vaciado».'); },
    async clearEmpty() { await this.callSvc('set_empty_point', {}, '✔ Punto de vaciado quitado'); },
    segDist(m, a, b) {
      const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy || 1e-9;
      const t = Math.max(0, Math.min(1, ((m[0] - a[0]) * dx + (m[1] - a[1]) * dy) / L));
      return Math.hypot(m[0] - a[0] - t * dx, m[1] - a[1] - t * dy);
    },
    // ---- editing an existing wall or zone
    zoneGeom(z) {
      const P = z.points_m;
      const wall = z.kind !== 'nomop' && (z.wall || P.length === 2);
      if (wall) {
        if (P.length === 2) return { wall: true, a: P[0].slice(), b: P[1].slice() };
        // stored as a thin strip: its centre line, without the bit added past each end
        let a = [(P[0][0] + P[3][0]) / 2, (P[0][1] + P[3][1]) / 2], b = [(P[1][0] + P[2][0]) / 2, (P[1][1] + P[2][1]) / 2];
        const half = Math.hypot(P[0][0] - P[3][0], P[0][1] - P[3][1]) / 2, L = Math.hypot(b[0] - a[0], b[1] - a[1]);
        if (L > 2 * half + 0.02) { const ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L; a = [a[0] + ux * half, a[1] + uy * half]; b = [b[0] - ux * half, b[1] - uy * half]; }
        return { wall: true, a, b };
      }
      const xs = P.map(p => p[0]), ys = P.map(p => p[1]);
      return { wall: false, a: [Math.min(...xs), Math.min(...ys)], b: [Math.max(...xs), Math.max(...ys)] };
    },
    startEdit(i) {
      const z = this.curZones()[i]; if (!z) return;
      this.mtool = null; this.mpts = [];
      this.edit = Object.assign({ i, kind: z.kind, name: z.name || '' }, this.zoneGeom(z));
      this.msg = ''; this.render();
    },
    editHandles() {
      const e = this.edit; if (!e) return [];
      const c = [(e.a[0] + e.b[0]) / 2, (e.a[1] + e.b[1]) / 2];
      if (e.wall) return [['a', e.a], ['b', e.b], ['move', c]];
      return [['a', e.a], ['b', e.b], ['ab', [e.a[0], e.b[1]]], ['ba', [e.b[0], e.a[1]]], ['move', c]];
    },
    editHit(cx, cy) {
      let best = null, bd = 34;
      for (const [id, m] of this.editHandles()) {
        const s = this.toScreen(m); if (!s) continue;
        const d = Math.hypot(s[0] - cx, s[1] - cy);
        if (d < bd) { bd = d; best = id; }
      }
      return best;
    },
    editDrag(h, m, start, base) {
      const e = this.edit;
      if (h === 'a') e.a = m;
      else if (h === 'b') e.b = m;
      else if (h === 'ab') { e.a = [m[0], e.a[1]]; e.b = [e.b[0], m[1]]; }
      else if (h === 'ba') { e.b = [m[0], e.b[1]]; e.a = [e.a[0], m[1]]; }
      else if (h === 'move') {
        const dx = m[0] - start[0], dy = m[1] - start[1];
        e.a = [base.a[0] + dx, base.a[1] + dy]; e.b = [base.b[0] + dx, base.b[1] + dy];
      }
      this.redrawShapes();
    },
    editPoints() {
      const e = this.edit;
      if (e.wall) {
        const [p, q] = [e.a, e.b];
        const ang = Math.abs(Math.atan2(q[1] - p[1], q[0] - p[0]) * 180 / Math.PI) % 180;
        if (ang < 8 || ang > 172) return [p, [q[0], p[1]]];
        if (Math.abs(ang - 90) < 8) return [p, [p[0], q[1]]];
        return [p, q];
      }
      const x0 = Math.min(e.a[0], e.b[0]), x1 = Math.max(e.a[0], e.b[0]), y0 = Math.min(e.a[1], e.b[1]), y1 = Math.max(e.a[1], e.b[1]);
      return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    },
    async saveEdit() {
      const e = this.edit; if (!e) return;
      const pts = this.editPoints();
      const len = e.wall ? Math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]) : Math.min(pts[2][0] - pts[0][0], pts[2][1] - pts[0][1]);
      if (len < 0.1) { this.msg = '⚠️ Es demasiado pequeña'; this.render(); return; }
      const zones = this.curZones().map(z => ({ kind: z.kind, name: z.name || '', points_m: z.points_m }));
      zones[e.i] = { kind: e.kind, name: e.name || (e.wall ? 'Pared' : e.kind === 'nomop' ? 'Sin fregar' : 'Prohibida'), points_m: pts.map(p => p.map(v => Math.round(v * 1000) / 1000)) };
      this.edit = null;
      await this.putZones(zones, '✔ Cambios guardados en el robot');
    },
    cancelEdit() { this.edit = null; this.msg = ''; this.render(); },
    async deleteEdit() { const i = this.edit && this.edit.i; this.edit = null; if (i != null) await this.delZone(i); },
    redrawShapes() { const svg = this.el && this.el.querySelector('#rbMapIn svg'); if (svg) svg.innerHTML = this.shapes(); },
    zonePoints() {
      const [p, q] = this.mpts;
      if (this.mtool === 'split') return [p, q];
      if (this.mtool === 'wall') {
        // straighten nearly horizontal / vertical walls (within 8°)
        const ang = Math.abs(Math.atan2(q[1] - p[1], q[0] - p[0]) * 180 / Math.PI) % 180;
        if (ang < 8 || ang > 172) return [p, [q[0], p[1]]];
        if (Math.abs(ang - 90) < 8) return [p, [p[0], q[1]]];
        return [p, q];
      }
      return [p, [q[0], p[1]], q, [p[0], q[1]]];
    },
    zsig(zs) { return (zs || []).map(z => z.kind + ':' + z.points_m.map(p => p.map(v => Number(v).toFixed(2)).join(',')).join(';')).join('|'); },
    curZones() {
      const fromMap = (mapA().zones || []).map(z => ({ kind: z.kind, name: z.name || '', points_m: z.points_m, wall: !!z.wall }));
      // Right after a save the map may still show the old list: use what was sent.
      const loc = this.zLocal;
      if (loc && Date.now() - loc.t < 120000 && this.zsig(loc.zones) !== this.zsig(fromMap)) return loc.zones.map(z => Object.assign({}, z));
      this.zLocal = null;
      return fromMap;
    },
    async putZones(zones, ok) {
      if (this.busy) return;
      if (await this.callSvc('set_zones', { zones }, ok)) this.zLocal = { zones, t: Date.now() };
      this.render();
    },
    async saveShape() {
      if (this.mtool === 'empty') {
        if (!this.mpts.length) { this.msg = '⚠️ Toca en el mapa dónde quieres que te espere'; this.render(); return; }
        const [x, y] = this.mpts[this.mpts.length - 1];
        await this.callSvc('set_empty_point', { x: Math.round(x * 1000) / 1000, y: Math.round(y * 1000) / 1000 }, '✔ Punto de vaciado guardado');
        this.mtool = null; this.mpts = []; this.render(); return;
      }
      if (this.mpts.length < 2) { this.msg = '⚠️ Toca dos puntos en el mapa'; this.render(); return; }
      if (this.mtool === 'split') {
        if (!this.mroom) { this.msg = '⚠️ Elige la habitación a dividir'; this.render(); return; }
        const [a, b] = this.mpts;
        const inp = this.el.querySelector('#rbNewRoom'); const nm = inp && inp.value.trim();
        const data = { room: this.mroom, start: a, end: b }; if (nm) data.name = nm;
        await this.callSvc('split_room', data, '✔ Enviado. En unos segundos aparecerá la nueva habitación' + (nm ? ' «' + nm + '»' : '') + '. Si el nombre ha caído en la parte equivocada, cámbialo abajo.');
      } else {
        const kind = this.mtool === 'nomop' ? 'nomop' : 'nogo';
        const zones = this.curZones();
        zones.push({ kind, name: this.mtool === 'wall' ? 'Pared' : (kind === 'nomop' ? 'Sin fregar' : 'Prohibida'), points_m: this.zonePoints() });
        await this.putZones(zones, '✔ Guardado en el robot');
      }
      this.mtool = null; this.mpts = []; this.newRoomName = '';
      [3000, 8000].forEach(t => setTimeout(() => this.render(), t));
    },
    // Borrar asks for a second tap, so a stray touch cannot wipe a wall.
    async askDel(i) {
      clearTimeout(this._delT);
      if (this.delAsk === i) { this.delAsk = null; this.edit = null; await this.delZone(i); return; }
      this.delAsk = i; this.msg = 'Pulsa otra vez «¿Seguro?» para borrarla.'; this.render();
      this._delT = setTimeout(() => { if (this.delAsk === i) { this.delAsk = null; this.msg = ''; this.render(); } }, 5000);
    },
    async delZone(i) {
      const zones = this.curZones().filter((_, k) => k !== i);
      await this.putZones(zones, '✔ Borrado del robot');
      [3000, 8000].forEach(t => setTimeout(() => this.render(), t));
    },
    async renameRoom(id) {
      const inp = this.el.querySelector('#rbRoom' + id), sel = this.el.querySelector('#rbMat' + id);
      const data = { room: id };
      if (inp && inp.value.trim()) data.name = inp.value.trim();
      if (sel) data.material = Number(sel.value);
      await this.callSvc('update_room', data, '✔ Habitación actualizada en el robot');
      [3000, 8000].forEach(t => setTimeout(() => this.render(), t));
    },
    toggleMerge(id) { const s = new Set(this.mergeSel); s.has(id) ? s.delete(id) : s.add(id); this.mergeSel = [...s]; this.render(); },
    async merge() {
      if (this.mergeSel.length < 2) { this.msg = '⚠️ Elige dos habitaciones que se toquen'; this.render(); return; }
      await this.callSvc('merge_rooms', { rooms: this.mergeSel }, '✔ Enviado. El robot devolverá el mapa con las habitaciones unidas.');
      this.mergeSel = [];
      [4000, 10000].forEach(t => setTimeout(() => this.render(), t));
    },
    askDelRoom(id) { this.delRoom = this.delRoom === id ? null : id; this.confirm = null; this.msg = ''; this.render(); },
    async doDelRoom(into) {
      const id = this.delRoom; this.delRoom = null;
      await this.callSvc('delete_room', { room: id, into }, '✔ Enviado. El espacio de la habitación pasa a la que has elegido.');
      [4000, 10000].forEach(t => setTimeout(() => this.render(), t));
    },
    askMap(kind) { this.confirm = this.confirm === kind ? null : kind; this.delRoom = null; this.msg = ''; this.render(); },
    async doMap() {
      const kind = this.confirm; this.confirm = null;
      if (kind === 'delmap') await this.callSvc('delete_map', {}, '✔ Mapa borrado del robot.');
      else if (kind === 'remap') await this.callSvc('start_mapping', {}, '✔ Rufus ha salido a hacer el mapa nuevo. Cuando vuelva a la base se guardará solo.');
      [4000, 10000].forEach(t => setTimeout(() => this.render(), t));
    },
    shapes() {
      const A = mapA(); if (!A.calibration_points) return '';
      const tf = affine(A.calibration_points);
      const pts = ps => ps.map(p => tf.toPx(p[0], p[1]).map(v => v.toFixed(1)).join(',')).join(' ');
      const sc = (this.mz && this.mz.s) || 1;
      let shapes = this.curZones().map((z, i) => {
        if (this.edit && this.edit.i === i) return '';
        const col = z.kind === 'nomop' ? '#4fb5a8' : '#e07a73';
        const P = z.points_m;
        const line = P.length === 2 ? P : (z.wall && P.length === 4) ? [[(P[0][0] + P[3][0]) / 2, (P[0][1] + P[3][1]) / 2], [(P[1][0] + P[2][0]) / 2, (P[1][1] + P[2][1]) / 2]] : null;
        return line
          ? `<polyline points="${pts(line)}" stroke="${col}" stroke-width="5" fill="none" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`
          : `<polygon points="${pts(z.points_m)}" fill="${col}" fill-opacity=".3" stroke="${col}" stroke-width="3" vector-effect="non-scaling-stroke"/>`;
      }).join('');
      const ep = this.mtool === 'empty' && this.mpts.length ? this.mpts[this.mpts.length - 1] : attrs().empty_point;
      if (ep) {
        const [x, y] = tf.toPx(ep[0], ep[1]), r1 = (10 / sc).toFixed(2), r2 = (3.5 / sc).toFixed(2);
        // the square the robot cleans on arrival; it ends on its corner = the point
        const hs = Number(attrs().spot_half == null ? 0.75 : attrs().spot_half), cx = ep[0] - hs, cy = ep[1] + Number(attrs().spot_dy == null ? 0.1 : attrs().spot_dy);
        const sq = [[cx - hs, cy - hs], [cx + hs, cy - hs], [cx + hs, cy + hs], [cx - hs, cy + hs]];
        if (hs > 0) shapes += `<polygon points="${pts(sq)}" fill="#c9a227" fill-opacity=".08" stroke="#c9a227" stroke-width="2" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>`;
        shapes += `<circle cx="${x}" cy="${y}" r="${r1}" fill="#c9a227" stroke="#000" stroke-width="2" vector-effect="non-scaling-stroke"/><circle cx="${x}" cy="${y}" r="${r2}" fill="#000"/>`;
      }
      if (this.mpts.length && this.mtool !== 'empty') {
        const dp = this.mpts.length === 2 ? this.zonePoints() : this.mpts;
        const shape = dp.length === 4 ? `<polygon points="${pts(dp)}" fill="#f4d35e" fill-opacity=".3" stroke="#f4d35e" stroke-width="3" stroke-dasharray="8 5" vector-effect="non-scaling-stroke"/>` : dp.length === 2 ? `<polyline points="${pts(dp)}" stroke="#f4d35e" stroke-width="5" stroke-dasharray="10 6" fill="none" vector-effect="non-scaling-stroke"/>` : '';
        const sc = (this.mz && this.mz.s) || 1, rr = (7 / sc).toFixed(2);
        shapes += shape + this.mpts.map(p => { const [x, y] = tf.toPx(p[0], p[1]); return `<circle cx="${x}" cy="${y}" r="${rr}" fill="#f4d35e" stroke="#000" stroke-width="2" vector-effect="non-scaling-stroke"/>`; }).join('');
      }
      if (this.edit) {
        const e = this.edit, P = this.editPoints(), col = '#f4d35e';
        shapes += e.wall ? `<polyline points="${pts(P)}" stroke="${col}" stroke-width="6" fill="none" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`
          : `<polygon points="${pts(P)}" fill="${col}" fill-opacity=".25" stroke="${col}" stroke-width="3" vector-effect="non-scaling-stroke"/>`;
        shapes += this.editHandles().map(([id, m]) => { const [x, y] = tf.toPx(m[0], m[1]); const r = ((id === 'move' ? 9 : 11) / sc).toFixed(2); return `<circle cx="${x}" cy="${y}" r="${r}" fill="${id === 'move' ? '#4f8fd6' : '#f4d35e'}" stroke="#000" stroke-width="2" vector-effect="non-scaling-stroke"/>`; }).join('');
      }
      return shapes;
    },
    mapView() {
      const A = mapA(), st = H().states[MAPE];
      if (!st || !A.calibration_points) return '<div style="padding:30px;color:var(--secondary-text-color)">El mapa todavía no ha llegado del robot.</div>';
      const tf = affine(A.calibration_points), W = A.width, Hh = A.height;
      const pts = ps => ps.map(p => tf.toPx(p[0], p[1]).map(v => v.toFixed(1)).join(',')).join(' ');
      const shapes = this.shapes();
      const z = this.mz || { s: 1, x: 0, y: 0 };
      const zb = (icon, act) => `<div onpointerdown="event.stopPropagation()" onpointerup="event.stopPropagation();${act}" style="cursor:pointer;width:44px;height:44px;border-radius:12px;background:rgba(20,20,20,.85);border:1px solid rgba(255,255,255,.15);display:flex;align-items:center;justify-content:center"><ha-icon icon="${icon}" style="--mdc-icon-size:24px"></ha-icon></div>`;
      return `<div id="rbMapVp" onpointerdown="window.__rbEd.pz(event)" onpointermove="window.__rbEd.pz(event)" onpointerup="window.__rbEd.pz(event)" onpointercancel="window.__rbEd.pz(event)" onwheel="window.__rbEd.pzWheel(event)" style="position:relative;width:100%;background:#141414;border-radius:14px;overflow:hidden;touch-action:none;user-select:none;-webkit-user-select:none;cursor:${this.mtool ? 'crosshair' : 'grab'}">
        <div id="rbMapIn" style="position:relative;transform-origin:0 0;transform:translate(${z.x}px,${z.y}px) scale(${z.s});will-change:transform"><img draggable="false" src="${st.attributes.entity_picture}&v=${encodeURIComponent(st.state)}" style="width:100%;display:block;pointer-events:none"><svg viewBox="0 0 ${W} ${Hh}" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none">${shapes}</svg></div>
        <div style="position:absolute;top:8px;right:8px;display:flex;gap:6px;align-items:center"><span id="rbZoomLbl" style="font-size:13px;font-weight:700;color:#f4d35e;text-shadow:0 1px 3px #000">${z.s > 1.01 ? z.s.toFixed(1) + '×' : ''}</span>${zb('mdi:plus', 'window.__rbEd.zoomBy(1.5)')}${zb('mdi:minus', 'window.__rbEd.zoomBy(1/1.5)')}${zb('mdi:fit-to-screen-outline', 'window.__rbEd.zreset()')}</div>
      </div>`;
    },
    label(t) { return `<div style="font-size:13px;color:var(--secondary-text-color);margin:2px 0 6px">${t}</div>`; },
    render() {
      if (!this.el) return;
      const A = attrs(); const plans = A.plans || []; const rooms = A.rooms || [];
      const rn = id => (rooms.find(r => r.id === id) || {}).name || ('Hab. ' + id);
      const tabBtn = (k, l, ic) => `<div onpointerup="window.__rbEd.open('${k}')" style="cursor:pointer;display:flex;align-items:center;gap:8px;padding:10px 18px;border-radius:12px;font-weight:700;background:${this.tab === k ? 'rgba(79,143,214,.28)' : 'transparent'};color:${this.tab === k ? 'var(--primary-text-color)' : 'var(--secondary-text-color)'}"><ha-icon icon="${ic}" style="--mdc-icon-size:20px"></ha-icon>${l}</div>`;
      const sync = A.synced === true ? '<span style="color:#5f9e63">✔ Copiado en el robot</span>' : A.synced === false ? '<span style="color:#d4a95f">⏳ Pendiente de copiar al robot</span>' : '<span style="color:var(--secondary-text-color)">Comprobando el robot…</span>';
      let body = '';
      if (this.tab === 'plans') {
        const d = this.draft || this.blank();
        const list = plans.map((p, i) => `<div onpointerup="window.__rbEd.pick(${i})" style="cursor:pointer;display:flex;align-items:center;gap:10px;padding:12px;border-radius:14px;background:${i === this.sel ? 'rgba(79,143,214,.22)' : 'rgba(255,255,255,.04)'};border:1px solid ${i === this.sel ? '#4f8fd6' : 'transparent'}"><div style="flex:1;min-width:0"><div style="font-weight:700;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;${p.enable ? '' : 'opacity:.5'}">${esc(p.name)}</div><div style="font-size:12px;color:var(--secondary-text-color)">${p.time} · ${ORD.filter(x => p.days.includes(x)).map(x => DN[x]).join(' ')}</div><div style="font-size:12px;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${p.rooms.length ? p.rooms.map(rn).join(', ') : 'Toda la casa'}</div></div><div onpointerup="event.stopPropagation();window.__rbEd.toggleEnable(${i})" style="width:46px;height:26px;border-radius:13px;background:${p.enable ? '#4f8fd6' : 'rgba(255,255,255,.18)'};position:relative;flex:none;cursor:pointer"><span style="position:absolute;top:3px;left:${p.enable ? 23 : 3}px;width:20px;height:20px;border-radius:50%;background:#fff"></span></div></div>`).join('');
        const newBtn = plans.length < 10 ? `<div onpointerup="window.__rbEd.pick(-1)" style="cursor:pointer;padding:12px;border-radius:14px;border:1px dashed rgba(255,255,255,.25);display:flex;align-items:center;justify-content:center;gap:8px;font-weight:700;color:${this.sel < 0 ? '#7fb2ec' : 'var(--secondary-text-color)'}"><ha-icon icon="mdi:plus" style="--mdc-icon-size:20px"></ha-icon>Nuevo horario</div>` : '';
        const daysRow = ORD.map(x => this.chip(DN[x], '', d.days.includes(x), `window.__rbEd.toggleDay('${x}')`, '#4f8fd6', 46)).join('');
        const roomRow = this.chip('Toda la casa', 'mdi:home', !d.rooms.length, `window.__rbEd.toggleRoom('all')`, '#5f9e63', 50) + rooms.map(r => this.chip((d.rooms.includes(r.id) ? (d.rooms.indexOf(r.id) + 1) + '. ' : '') + r.name, '', d.rooms.includes(r.id), `window.__rbEd.toggleRoom(${r.id})`, '#5f9e63', 50)).join('');
        const fanRow = FAN.map((f, i) => this.chip(f[0], f[1], d.fan === i, `window.__rbEd.set('fan',${i})`, '#4f8fd6')).join('');
        const watRow = WAT.map(w => this.chip(w[0], w[1], d.water === w[2], `window.__rbEd.set('water',${w[2]})`, '#4fb5a8')).join('');
        body = `<div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : 'minmax(200px,28%) minmax(0,1fr)'};grid-template-rows:${this.narrow ? 'auto minmax(0,1fr)' : 'minmax(0,1fr)'};gap:14px;flex:1;min-height:0;padding:0 14px 12px">
          <div style="display:flex;flex-direction:${this.narrow ? 'row' : 'column'};gap:8px;overflow:auto;${this.narrow ? 'max-height:120px' : ''}">${list}${newBtn}</div>
          <div style="display:flex;flex-direction:column;gap:10px;overflow:auto;min-width:0;padding-right:4px">
            <div style="display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap">
              <div style="flex:1;min-width:240px">${this.label('Nombre')}<input id="rbName" value="${esc(d.name)}" maxlength="30" style="width:100%;box-sizing:border-box;height:48px;border-radius:12px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.05);color:var(--primary-text-color);font-size:17px;padding:0 14px" oninput="window.__rbEd.draft.name=this.value">
                ${this.label('<span style="display:block;margin-top:10px">Días</span>')}<div style="display:flex;gap:6px">${daysRow}</div></div>
              <div>${this.label('Hora')}${this.stepper(d.time, "window.__rbEd.step.bind(window.__rbEd,'h')", "window.__rbEd.step.bind(window.__rbEd,'m')")}</div>
            </div>
            ${this.label('Habitaciones')}<div style="font-size:12px;color:var(--secondary-text-color);margin:-2px 0 6px">Tócalas en el orden en que quieres que las limpie</div><div style="display:flex;gap:6px;flex-wrap:wrap">${roomRow}</div>
            <div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : '1fr 1fr'};gap:14px"><div>${this.label('Potencia de aspiración')}<div style="display:flex;gap:6px">${fanRow}</div></div><div>${this.label('Fregado')}<div style="display:flex;gap:6px">${watRow}</div></div></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">${this.toggle('Repasar dos veces', 'mdi:repeat', d.twice, "window.__rbEd.set('twice',!window.__rbEd.draft.twice)")}${this.toggle('Activo', 'mdi:calendar-check', d.enable, "window.__rbEd.set('enable',!window.__rbEd.draft.enable)")}</div>
          </div></div>
          <div style="display:flex;align-items:center;gap:10px;padding:10px 14px;border-top:1px solid rgba(255,255,255,.08);flex-wrap:wrap">
            <div style="flex:1;min-width:0;font-size:14px;overflow:hidden;text-overflow:ellipsis">${esc(this.msg) || sync}</div>
            ${this.sel >= 0 ? `<div onpointerup="window.__rbEd.remove()" style="cursor:pointer;padding:12px 18px;border-radius:12px;background:rgba(224,122,115,.18);color:#e07a73;font-weight:700;display:flex;gap:6px;align-items:center"><ha-icon icon="mdi:delete" style="--mdc-icon-size:20px"></ha-icon>Borrar</div>` : ''}
            <div onpointerup="window.__rbEd.save()" style="cursor:pointer;padding:12px 22px;border-radius:12px;background:#4f8fd6;color:#fff;font-weight:700;display:flex;gap:6px;align-items:center"><ha-icon icon="mdi:content-save" style="--mdc-icon-size:20px"></ha-icon>Guardar</div>
          </div>`;
      } else if (this.tab === 'map') {
        const A = mapA(); const mrooms = A.rooms || rooms; const zones = this.curZones();
        const rname = id => (mrooms.find(r => r.id === id) || {}).name || ('Habitación ' + id);
        const TOOLS = [['wall', 'Pared invisible', 'mdi:wall', '#e07a73'], ['nogo', 'Zona prohibida', 'mdi:cancel', '#e07a73'], ['nomop', 'Zona sin fregar', 'mdi:water-off', '#4fb5a8'], ['split', 'Nueva habitación', 'mdi:vector-square-plus', '#d4a95f'], ['empty', 'Punto de vaciado', 'mdi:delete-variant', '#c9a227']];
        const help = { wall: 'Toca el principio y el final de la pared en el mapa. Pellizca para ampliar y arrastra con dos dedos para moverte.', nogo: 'Toca dos esquinas opuestas de la zona prohibida.', nomop: 'Toca dos esquinas opuestas de la zona donde no debe fregar.', empty: 'Toca en el mapa dónde quieres que Rufus te espere cuando el depósito esté lleno (por ejemplo, junto al cubo de basura). Se marca con un círculo dorado; el recuadro de puntos es lo que limpia al llegar antes de pararse en el círculo.', split: 'Elige la habitación que quieres partir, toca dos puntos en el mapa para la línea de corte y escribe el nombre de la habitación nueva.' };
        const tools = TOOLS.map(t => this.chip(t[1], t[2], this.mtool === t[0], `window.__rbEd.mapTool('${t[0]}')`, t[3], 58)).join('');
        const btnS = (bg, col) => `cursor:pointer;height:44px;padding:0 16px;border-radius:12px;background:${bg};color:${col || '#fff'};font-weight:700;display:flex;align-items:center;justify-content:center;gap:6px`;
        const splitBox = this.mtool === 'split' ? `<div style="display:flex;gap:6px;flex-wrap:wrap">${mrooms.map(r => this.chip(r.name, '', this.mroom === r.id, `window.__rbEd.mroom=${r.id};window.__rbEd.render()`, '#d4a95f', 40)).join('')}</div>
            <input id="rbNewRoom" placeholder="Nombre de la habitación nueva" maxlength="20" value="${esc(this.newRoomName || '')}" oninput="window.__rbEd.newRoomName=this.value" style="height:44px;border-radius:12px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.05);color:var(--primary-text-color);font-size:15px;padding:0 12px">` : '';
        const toolPanel = this.mtool ? `<div style="display:flex;flex-direction:column;gap:8px;padding:12px;border-radius:14px;background:rgba(244,211,94,.06);border:1px solid rgba(244,211,94,.25)"><div style="font-size:14px;color:#f4d35e">${help[this.mtool]}</div>${splitBox}<div style="display:flex;gap:8px"><div onpointerup="window.__rbEd.saveShape()" style="${btnS('#4f8fd6')};flex:1;height:48px"><ha-icon icon="mdi:content-save" style="--mdc-icon-size:20px"></ha-icon>${this.mtool === 'split' ? 'Crear habitación' : this.mtool === 'empty' ? 'Guardar punto' : 'Guardar en el robot'}</div><div onpointerup="window.__rbEd.mapTool(null)" style="${btnS('rgba(255,255,255,.08)', 'var(--primary-text-color)')};height:48px">Cancelar</div></div></div>` : '';
        const epSet = !!attrs().empty_point, parked = !!attrs().parked;
        const emptyBox = `<div style="font-size:13px;color:var(--secondary-text-color)">${epSet ? 'Cuando el depósito esté lleno, al acabar de limpiar Rufus irá al círculo dorado y te esperará allí. Al pulsar «Ya lo he vaciado» vuelve a la base (y si nadie lo vacía en 3 horas o le queda poca batería, vuelve solo).' + ((attrs().empty_point_only_when || []).length ? ' Solo lo hace si: ' + attrs().empty_point_only_when.map(id => esc(((H().states[id] || {}).attributes || {}).friendly_name || id)).join(' y ') + '.' : '') : 'Marca con «Punto de vaciado» dónde quieres que Rufus te espere cuando el depósito esté lleno.'}${parked ? ' <b style="color:#c9a227">Ahora mismo te está esperando.</b>' : ''}</div>${epSet ? `<div style="display:flex;gap:8px"><div onpointerup="window.__rbEd.goEmpty()" style="${btnS('rgba(201,162,39,.2)', '#e0c060')};flex:1"><ha-icon icon="mdi:map-marker-path" style="--mdc-icon-size:20px"></ha-icon>Ir ahora</div><div onpointerup="window.__rbEd.mapTool('empty')" style="${btnS('rgba(255,255,255,.08)', 'var(--primary-text-color)')}">Mover</div><div onpointerup="window.__rbEd.clearEmpty()" style="${btnS('rgba(224,122,115,.18)', '#e07a73')}">Quitar</div></div>` : ''}`;
        const ed = this.edit;
        const editPanel = ed ? `<div style="display:flex;flex-direction:column;gap:8px;padding:12px;border-radius:14px;background:rgba(244,211,94,.06);border:1px solid rgba(244,211,94,.25)"><div style="font-size:14px;color:#f4d35e">Editando ${ed.wall ? 'la pared' : 'la zona'} ${ed.i + 1}. Arrastra los puntos amarillos para ${ed.wall ? 'cambiar sus extremos' : 'cambiar su tamaño'} y el azul para moverla. Puedes ampliar el mapa con dos dedos.</div><div style="display:flex;gap:8px"><div onpointerup="window.__rbEd.saveEdit()" style="${btnS('#4f8fd6')};flex:1;height:48px"><ha-icon icon="mdi:content-save" style="--mdc-icon-size:20px"></ha-icon>Guardar cambios</div><div onpointerup="window.__rbEd.askDel(${ed.i})" style="${this.delAsk === ed.i ? btnS('#e07a73') : btnS('rgba(224,122,115,.18)', '#e07a73')};height:48px">${this.delAsk === ed.i ? '¿Seguro?' : 'Borrar'}</div><div onpointerup="window.__rbEd.cancelEdit()" style="${btnS('rgba(255,255,255,.08)', 'var(--primary-text-color)')};height:48px">Cancelar</div></div></div>` : (!this.mtool && zones.length ? '<div style="font-size:13px;color:var(--secondary-text-color)">Toca una pared o zona en el mapa (o «Editar» en la lista) para cambiarla de sitio o de tamaño.</div>' : '');
        const zoneList = zones.length ? zones.map((z, i) => `<div style="display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:12px;background:rgba(255,255,255,.05)"><ha-icon icon="${(z.wall || z.points_m.length === 2) ? 'mdi:wall' : z.kind === 'nomop' ? 'mdi:water-off' : 'mdi:cancel'}" style="--mdc-icon-size:20px;color:${z.kind === 'nomop' ? '#4fb5a8' : '#e07a73'}"></ha-icon><span style="flex:1;font-size:14px">${esc(z.name || ((z.wall || z.points_m.length === 2) ? 'Pared' : 'Zona'))} ${i + 1}</span><div onpointerup="window.__rbEd.startEdit(${i})" style="cursor:pointer;padding:6px 10px;border-radius:10px;background:${this.edit && this.edit.i === i ? '#f4d35e' : 'rgba(244,211,94,.15)'};color:${this.edit && this.edit.i === i ? '#000' : '#f4d35e'};font-size:13px;font-weight:700">Editar</div><div onpointerup="window.__rbEd.askDel(${i})" style="cursor:pointer;padding:6px 10px;border-radius:10px;background:${this.delAsk === i ? '#e07a73' : 'rgba(224,122,115,.18)'};color:${this.delAsk === i ? '#fff' : '#e07a73'};font-size:13px;font-weight:700">${this.delAsk === i ? '¿Seguro?' : 'Borrar'}</div></div>`).join('') : '<div style="color:var(--secondary-text-color);font-size:14px">No hay paredes ni zonas guardadas.</div>';
        const delPanel = r => {
          const nb = (r.neighbors && r.neighbors.length ? r.neighbors : mrooms.filter(x => x.id !== r.id).map(x => x.id)).filter(id => id !== r.id);
          return `<div style="display:flex;flex-direction:column;gap:8px;padding:10px;margin:2px 0 6px 36px;border-radius:12px;background:rgba(224,122,115,.08);border:1px solid rgba(224,122,115,.3)">
            <div style="font-size:13px">El robot no deja un hueco sin habitación: el suelo de <b>${esc(r.name)}</b> pasará a formar parte de la habitación que elijas.</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">${nb.map(id => `<div onpointerup="window.__rbEd.doDelRoom(${id})" style="${btnS('rgba(224,122,115,.25)', '#f0a39d')};height:38px;font-size:13px">Unir a ${esc(rname(id))}</div>`).join('')}<div onpointerup="window.__rbEd.askDelRoom(${r.id})" style="${btnS('rgba(255,255,255,.08)', 'var(--primary-text-color)')};height:38px;font-size:13px">Cancelar</div></div></div>`;
        };
        const roomList = mrooms.map(r => `<div style="display:flex;align-items:center;gap:6px"><div onpointerup="window.__rbEd.toggleMerge(${r.id})" title="Unir" style="cursor:pointer;width:30px;height:36px;border-radius:8px;flex:none;display:flex;align-items:center;justify-content:center;background:${this.mergeSel.includes(r.id) ? '#9b6fb5' : 'rgba(255,255,255,.08)'}"><ha-icon icon="mdi:link-variant" style="--mdc-icon-size:18px"></ha-icon></div><input id="rbRoom${r.id}" value="${esc(r.named === false ? '' : r.name)}" placeholder="${esc(r.name)} (sin nombre)" maxlength="20" style="flex:1;min-width:0;height:36px;border-radius:10px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.05);color:var(--primary-text-color);font-size:14px;padding:0 10px"><select id="rbMat${r.id}" style="height:36px;border-radius:10px;background:#2a2a2a;color:var(--primary-text-color);border:1px solid rgba(255,255,255,.15)">${MAT.map(m => `<option value="${m[0]}" ${(r.material || 1) === m[0] ? 'selected' : ''}>${m[1]}</option>`).join('')}</select><div onpointerup="window.__rbEd.renameRoom(${r.id})" style="cursor:pointer;padding:9px 10px;border-radius:10px;background:rgba(79,143,214,.25);font-size:13px;font-weight:700">Guardar</div><div onpointerup="window.__rbEd.askDelRoom(${r.id})" title="Eliminar" style="cursor:pointer;width:36px;height:36px;border-radius:10px;flex:none;display:flex;align-items:center;justify-content:center;background:${this.delRoom === r.id ? '#e07a73' : 'rgba(224,122,115,.18)'}"><ha-icon icon="mdi:delete" style="--mdc-icon-size:18px;color:${this.delRoom === r.id ? '#fff' : '#e07a73'}"></ha-icon></div></div>${this.delRoom === r.id ? delPanel(r) : ''}`).join('');
        const confirmText = {
          delmap: 'Se borrará el mapa del robot con sus habitaciones, paredes y zonas. Los horarios por habitaciones dejarán de servir hasta que hagas uno nuevo. <b>No se puede deshacer.</b>',
          remap: 'Rufus saldrá a recorrer toda la casa para hacer un mapa nuevo y, al volver a la base, ese mapa <b>sustituirá al actual</b>. Después tendrás que volver a poner nombres, paredes y zonas. Déjale las puertas abiertas.',
        };
        const confirmBox = this.confirm ? `<div style="display:flex;flex-direction:column;gap:10px;padding:12px;border-radius:14px;background:rgba(224,122,115,.08);border:1px solid rgba(224,122,115,.35)"><div style="font-size:14px">${confirmText[this.confirm]}</div><div style="display:flex;gap:8px"><div onpointerup="window.__rbEd.doMap()" style="${btnS('#e07a73')};flex:1">${this.confirm === 'delmap' ? 'Sí, borrar el mapa' : 'Sí, empezar el mapa nuevo'}</div><div onpointerup="window.__rbEd.askMap(null)" style="${btnS('rgba(255,255,255,.08)', 'var(--primary-text-color)')}">Cancelar</div></div></div>` : '';
        const sec = t => `<div style="font-size:16px;font-weight:700">${t}</div>`;
        body = `<div style="display:flex;flex-direction:column;gap:12px;flex:1;min-height:0;padding:0 14px 12px;overflow:auto">
            ${this.mapView()}
            <div style="display:flex;gap:6px">${tools}</div>
            ${toolPanel}${editPanel}
            <div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : 'minmax(0,1fr) minmax(0,1.4fr)'};gap:18px;align-items:start">
              <div style="display:flex;flex-direction:column;gap:8px;min-width:0">
                ${sec('Paredes y zonas en el robot')}${zoneList}
                <div style="margin-top:10px">${sec('Punto de vaciado')}</div>
                ${emptyBox}
                <div style="margin-top:10px">${sec('Mapa')}</div>
                <div style="display:flex;gap:8px"><div onpointerup="window.__rbEd.askMap('remap')" style="${btnS(this.confirm === 'remap' ? '#4f8fd6' : 'rgba(79,143,214,.2)', this.confirm === 'remap' ? '#fff' : '#8db8e8')};flex:1"><ha-icon icon="mdi:map-search-outline" style="--mdc-icon-size:20px"></ha-icon>Mapear de nuevo</div><div onpointerup="window.__rbEd.askMap('delmap')" style="${btnS(this.confirm === 'delmap' ? '#e07a73' : 'rgba(224,122,115,.18)', this.confirm === 'delmap' ? '#fff' : '#e07a73')};flex:1"><ha-icon icon="mdi:map-remove" style="--mdc-icon-size:20px"></ha-icon>Borrar mapa</div></div>
                ${confirmBox}
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;min-width:0">
                ${sec('Habitaciones')}
                <div style="font-size:12px;color:var(--secondary-text-color)">Cambia el nombre o el tipo de suelo y pulsa Guardar. Para unir, marca dos con <ha-icon icon="mdi:link-variant" style="--mdc-icon-size:14px"></ha-icon>. Para crear una, usa «Nueva habitación» arriba.</div>
                ${roomList}
                ${this.mergeSel.length ? `<div onpointerup="window.__rbEd.merge()" style="${btnS('#9b6fb5')}"><ha-icon icon="mdi:link-variant" style="--mdc-icon-size:20px"></ha-icon>Unir ${this.mergeSel.length} habitaciones</div>` : ''}
              </div>
            </div>
          </div>
          <div style="padding:10px 14px;border-top:1px solid rgba(255,255,255,.08);font-size:14px">${esc(this.msg) || 'Los cambios se guardan directamente en el robot.'}</div>`;
      } else {
        const o = this.opts || {};
        const roomNow = rooms.map(r => this.chip((this.roomSel.includes(r.id) ? (this.roomSel.indexOf(r.id) + 1) + '. ' : '') + r.name, 'mdi:floor-plan', this.roomSel.includes(r.id), `window.__rbEd.toggleRoomNow(${r.id})`, '#5f9e63', 64)).join('');
        body = `<div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : '1fr 1fr'};gap:18px;flex:1;min-height:0;padding:0 14px 12px;overflow:auto">
          <div style="display:flex;flex-direction:column;gap:10px">
            <div style="font-size:17px;font-weight:700">Limpiar habitaciones ahora</div>
            <div style="font-size:12px;color:var(--secondary-text-color);margin:-2px 0 6px">Tócalas en el orden en que quieres que las limpie</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${roomNow}</div>
            ${this.toggle('Dos pasadas', 'mdi:repeat', this.twiceNow, "window.__rbEd.twiceNow=!window.__rbEd.twiceNow;window.__rbEd.render()")}
            <div onpointerup="window.__rbEd.cleanNow()" style="cursor:pointer;height:58px;border-radius:14px;background:#4f8fd6;color:#fff;font-weight:700;font-size:16px;display:flex;align-items:center;justify-content:center;gap:8px"><ha-icon icon="mdi:play" style="--mdc-icon-size:24px"></ha-icon>Limpiar selección</div>
          </div>
          <div style="display:flex;flex-direction:column;gap:10px">
            <div style="font-size:17px;font-weight:700">Opciones del robot</div>
            ${this.toggle('Repasar siempre dos veces', 'mdi:repeat', !!o.twice, "window.__rbEd.opts.twice=!window.__rbEd.opts.twice;window.__rbEd.render()")}
            ${this.toggle('Turbo en alfombras', 'mdi:rug', !!o.carpet_turbo, "window.__rbEd.opts.carpet_turbo=!window.__rbEd.opts.carpet_turbo;window.__rbEd.render()")}
            ${this.toggle('No molestar (voz en silencio)', 'mdi:volume-off', !!o.quiet, "window.__rbEd.opts.quiet=!window.__rbEd.opts.quiet;window.__rbEd.render()")}
            <div style="display:flex;justify-content:space-around;align-items:center;padding:6px 0;${o.quiet ? '' : 'opacity:.4;pointer-events:none'}">
              <div style="text-align:center">${this.label('Desde')}${this.stepper(o.quiet_start || '22:00', "window.__rbEd.optStep.bind(window.__rbEd,'quiet_start','h')", "window.__rbEd.optStep.bind(window.__rbEd,'quiet_start','m')")}</div>
              <div style="text-align:center">${this.label('Hasta')}${this.stepper(o.quiet_end || '08:00', "window.__rbEd.optStep.bind(window.__rbEd,'quiet_end','h')", "window.__rbEd.optStep.bind(window.__rbEd,'quiet_end','m')")}</div>
            </div>
            <div onpointerup="window.__rbEd.saveOpts()" style="cursor:pointer;height:52px;border-radius:14px;background:rgba(79,143,214,.25);border:1px solid #4f8fd6;font-weight:700;display:flex;align-items:center;justify-content:center;gap:8px"><ha-icon icon="mdi:content-save" style="--mdc-icon-size:22px"></ha-icon>Guardar opciones</div>
            ${VOICEE() ? `<div style="font-size:17px;font-weight:700;margin-top:6px">Voz de los avisos</div><div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">${VOICES.map(v => this.chip((variables && variables.voice_custom_label && v[0] === 'Personalizada') ? variables.voice_custom_label : v[0], v[1], ((H().states[VOICEE()] || {}).state) === v[0], `window.__rbEd.setVoice('${v[0]}')`, '#9b6fb5', 56)).join('')}</div>` : ''}
          </div></div>
          <div style="padding:12px 18px;border-top:1px solid rgba(255,255,255,.08);font-size:14px">${esc(this.msg) || 'Las opciones se guardan en Home Assistant y en el robot.'}</div>`;
      }
      this.el.innerHTML = `<div style="display:flex;align-items:center;gap:8px;padding:12px 12px 10px 16px;flex-wrap:wrap"><ha-icon icon="mdi:robot-vacuum" style="--mdc-icon-size:26px;color:#4f8fd6"></ha-icon><div style="font-size:20px;font-weight:800;margin-right:10px">Rufus</div>${tabBtn('plans', 'Horarios', 'mdi:calendar-clock')}${tabBtn('rooms', 'Limpiar y opciones', 'mdi:play-circle-outline')}${tabBtn('map', 'Mapa, zonas y habitaciones', 'mdi:map-marker-path')}<div style="flex:1"></div><div onpointerup="window.__rbEd.close()" style="cursor:pointer;width:46px;height:46px;border-radius:12px;background:rgba(255,255,255,.08);display:flex;align-items:center;justify-content:center"><ha-icon icon="mdi:close" style="--mdc-icon-size:26px"></ha-icon></div></div>${body}`;
    },
  };
  window.__rbEd = ed;
}

window.__rbEd.host = this;
const A = entity.attributes || {}; const plans = A.plans || []; const rooms = A.rooms || [];
const ORD=['lun','mar','mie','jue','vie','sab','dom']; const DN={lun:'L',mar:'M',mie:'X',jue:'J',vie:'V',sab:'S',dom:'D'};
const rn = id => (rooms.find(r => r.id === id) || {}).name || id;
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const sync = A.synced === true ? '<span style="color:#5f9e63">✔ en el robot</span>' : A.synced === false ? '<span style="color:#d4a95f">⏳ copiando…</span>' : '';
const rows = plans.slice(0, 3).map(p => '<div style="display:flex;align-items:center;gap:10px;padding:6px 2px;border-top:1px solid rgba(255,255,255,.06);' + (p.enable ? '' : 'opacity:.45') + '"><div style="font-size:18px;font-weight:800;width:56px">' + p.time + '</div><div style="flex:1;min-width:0"><div style="font-weight:600;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">' + esc(p.name) + '</div><div style="font-size:12px;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">' + ORD.filter(x => p.days.includes(x)).map(x => DN[x]).join(' ') + ' · ' + (p.rooms.length ? p.rooms.map(rn).join(', ') : 'Toda la casa') + '</div></div></div>').join('');
const more = plans.length > 3 ? '<div style="font-size:12px;color:var(--secondary-text-color);padding-top:4px">y ' + (plans.length - 3) + ' más…</div>' : '';
const btn = (ic, l, act, col) => '<div onpointerup="' + act + '" style="cursor:pointer;flex:1;height:46px;border-radius:12px;background:rgba(255,255,255,.07);display:flex;align-items:center;justify-content:center;gap:6px;font-weight:700;font-size:13px"><ha-icon icon="' + ic + '" style="--mdc-icon-size:20px;color:' + col + '"></ha-icon>' + l + '</div>';
return '<div style="display:flex;flex-direction:column;gap:6px;height:100%"><div style="font-size:18px;font-weight:700;display:flex;align-items:center;gap:8px"><ha-icon icon="mdi:calendar-clock" style="--mdc-icon-size:22px;color:#9b6fb5"></ha-icon>Horarios<span style="margin-left:auto;font-size:12px;font-weight:600">' + sync + '</span></div>'
 + '<div style="flex:1;overflow:hidden">' + (rows || '<div style="color:var(--secondary-text-color);font-size:14px;padding:10px 0">Sin horarios</div>') + more + '</div>'
 + '<div style="display:flex;gap:8px">' + btn('mdi:pencil', 'Editar horarios', "window.__rbEd.open('plans')", '#9b6fb5') + btn('mdi:tune-variant', 'Opciones', "window.__rbEd.open('rooms')", '#4f8fd6') + btn('mdi:map-marker-path', 'Mapa y zonas', "window.__rbEd.open('map')", '#e07a73') + '</div></div>';
