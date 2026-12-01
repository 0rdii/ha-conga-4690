if (!window.__rbEd || window.__rbEd.v !== 5) {
  const H = () => document.querySelector('home-assistant').hass;
  const SENS = 'sensor.salon_rufus_horarios';
  const ORD = ['lun', 'mar', 'mie', 'jue', 'vie', 'sab', 'dom'];
  const DN = { lun: 'L', mar: 'M', mie: 'X', jue: 'J', vie: 'V', sab: 'S', dom: 'D' };
  const FAN = [['Apagado', 'mdi:fan-off'], ['Eco', 'mdi:leaf'], ['Normal', 'mdi:fan'], ['Turbo', 'mdi:fan-plus']];
  const WAT = [['Apagado', 'mdi:water-off', 10], ['Bajo', 'mdi:water-outline', 11], ['Medio', 'mdi:water', 12], ['Alto', 'mdi:waves', 13]];
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const attrs = () => (H().states[SENS] || { attributes: {} }).attributes;
  const ed = {
    v: 5, tab: 'plans', sel: -1, draft: null, roomSel: [], twiceNow: false, opts: null, msg: '', el: null,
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
      if (!this.el) {
        this.el = document.createElement('div');
        this.el.id = '__rbEditor';
        document.body.appendChild(this.el);
      }
      if (!this._onResize) { this._onResize = () => { if (this.el) this.place(); }; addEventListener('resize', this._onResize); }
      this.place();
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
      if (id === 'all') { this.draft.rooms = []; } else { const s = new Set(this.draft.rooms); s.has(id) ? s.delete(id) : s.add(id); this.draft.rooms = [...s].sort((a, b) => a - b); }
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
    async callSvc(svc, data, ok) {
      this.msg = 'Guardando…'; this.render();
      try { await H().callService('cecotec_conga', svc, data); this.msg = ok; }
      catch (e) { this.msg = '⚠️ ' + (e && e.message ? e.message : 'Error'); }
      setTimeout(() => this.render(), 300);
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
        const roomRow = this.chip('Toda la casa', 'mdi:home', !d.rooms.length, `window.__rbEd.toggleRoom('all')`, '#5f9e63', 50) + rooms.map(r => this.chip(r.name, '', d.rooms.includes(r.id), `window.__rbEd.toggleRoom(${r.id})`, '#5f9e63', 50)).join('');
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
            ${this.label('Habitaciones')}<div style="display:flex;gap:6px;flex-wrap:wrap">${roomRow}</div>
            <div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : '1fr 1fr'};gap:14px"><div>${this.label('Potencia de aspiración')}<div style="display:flex;gap:6px">${fanRow}</div></div><div>${this.label('Fregado')}<div style="display:flex;gap:6px">${watRow}</div></div></div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">${this.toggle('Repasar dos veces', 'mdi:repeat', d.twice, "window.__rbEd.set('twice',!window.__rbEd.draft.twice)")}${this.toggle('Activo', 'mdi:calendar-check', d.enable, "window.__rbEd.set('enable',!window.__rbEd.draft.enable)")}</div>
          </div></div>
          <div style="display:flex;align-items:center;gap:10px;padding:10px 14px;border-top:1px solid rgba(255,255,255,.08);flex-wrap:wrap">
            <div style="flex:1;min-width:0;font-size:14px;overflow:hidden;text-overflow:ellipsis">${esc(this.msg) || sync}</div>
            ${this.sel >= 0 ? `<div onpointerup="window.__rbEd.remove()" style="cursor:pointer;padding:12px 18px;border-radius:12px;background:rgba(224,122,115,.18);color:#e07a73;font-weight:700;display:flex;gap:6px;align-items:center"><ha-icon icon="mdi:delete" style="--mdc-icon-size:20px"></ha-icon>Borrar</div>` : ''}
            <div onpointerup="window.__rbEd.save()" style="cursor:pointer;padding:12px 22px;border-radius:12px;background:#4f8fd6;color:#fff;font-weight:700;display:flex;gap:6px;align-items:center"><ha-icon icon="mdi:content-save" style="--mdc-icon-size:20px"></ha-icon>Guardar</div>
          </div>`;
      } else {
        const o = this.opts || {};
        const roomNow = rooms.map(r => this.chip(r.name, 'mdi:floor-plan', this.roomSel.includes(r.id), `window.__rbEd.toggleRoomNow(${r.id})`, '#5f9e63', 64)).join('');
        body = `<div style="display:grid;grid-template-columns:${this.narrow ? '1fr' : '1fr 1fr'};gap:18px;flex:1;min-height:0;padding:0 14px 12px;overflow:auto">
          <div style="display:flex;flex-direction:column;gap:10px">
            <div style="font-size:17px;font-weight:700">Limpiar habitaciones ahora</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">${roomNow}</div>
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
          </div></div>
          <div style="padding:12px 18px;border-top:1px solid rgba(255,255,255,.08);font-size:14px">${esc(this.msg) || 'Las opciones se guardan en Home Assistant y en el robot.'}</div>`;
      }
      this.el.innerHTML = `<div style="display:flex;align-items:center;gap:8px;padding:12px 12px 10px 16px;flex-wrap:wrap"><ha-icon icon="mdi:robot-vacuum" style="--mdc-icon-size:26px;color:#4f8fd6"></ha-icon><div style="font-size:20px;font-weight:800;margin-right:10px">Rufus</div>${tabBtn('plans', 'Horarios', 'mdi:calendar-clock')}${tabBtn('rooms', 'Habitaciones y opciones', 'mdi:floor-plan')}<div style="flex:1"></div><div onpointerup="window.__rbEd.close()" style="cursor:pointer;width:46px;height:46px;border-radius:12px;background:rgba(255,255,255,.08);display:flex;align-items:center;justify-content:center"><ha-icon icon="mdi:close" style="--mdc-icon-size:26px"></ha-icon></div></div>${body}`;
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
 + '<div style="display:flex;gap:8px">' + btn('mdi:pencil', 'Editar horarios', "window.__rbEd.open('plans')", '#9b6fb5') + btn('mdi:floor-plan', 'Habitaciones', "window.__rbEd.open('rooms')", '#5f9e63') + '</div></div>';
