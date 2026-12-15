(() => {
  const check = $('marketing-check'), status = $('marketing-status');
  let busy = false;

  function show(report) {
    status.textContent = report.checked ? '上次巡检 '+report.checked+' WIB' : '尚无巡检记录，点击「立即巡检」开始';
    for (const key of ['discounts', 'flash', 'vouchers']) {
      const target = $('marketing-'+key), note = $('marketing-'+key+'-note');
      target.replaceChildren();
      const section = report[key];
      if (!section || section.error) {
        note.textContent = section?.error ? '本次未能核实 · '+section.error : '待巡检';
        continue;
      }
      const alerts = section.rows.filter(r => r.alert).length;
      const summaries = {
        discounts: alerts ? alerts+' 项需要核对续建' : '未来 7 天无待续建提醒',
        flash: alerts ? alerts+' 个时段需要处理' : '巡检时起未来 24 小时均有闪购覆盖',
        vouchers: alerts ? alerts+' 类常驻券需要处理' : '五类常驻券均有覆盖，未来 7 天无断档'
      };
      note.textContent = summaries[key];
      for (const r of section.rows) {
        const tr = el('tr');
        const values = {
          discounts: [r.name,r.category,r.end],
          flash: [r.start,r.end,r.count ?? '—'],
          vouchers: [r.category,r.current,r.end,r.next]
        }[key];
        for (const v of values) tr.append(el('td',String(v)));
        tr.append(el('td',r.status,r.alert?'ops-gap':''));
        target.append(tr);
      }
    }
  }

  async function update(force=false) {
    if (busy) return;
    busy = true;
    check.disabled = true;
    try {
      const last = await request('/api/marketing');
      show(last);
      if (force) {
        status.textContent = '正在核对卖家后台…'+(last.checked?' 上次巡检 '+last.checked+' WIB':'');
        show(await request('/api/action',{action:'marketing-check'}));
      }
    } catch (err) {
      status.textContent = '本次巡检未完成 · '+err.message+'。表内仅供回看。';
    } finally {
      check.disabled = false;
      busy = false;
    }
  }
  check.onclick = () => update(true);
  window.loadMarketing = () => update();
  window.addEventListener('focus', () => { if (!$('marketing').hidden) update(); });
})();
