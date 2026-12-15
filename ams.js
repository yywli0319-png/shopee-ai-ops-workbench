(() => {
  const portal = 'https://seller.shopee.co.id/portal/web-seller-affiliate/';
  const number = value => value == null ? '—' : Number(value).toLocaleString('zh-CN', {maximumFractionDigits: 2});
  const rate = value => value == null ? '—' : number(value) + '%';
  const change = value => value == null ? '—' : (value > 0 ? '↑ ' : value < 0 ? '↓ ' : '') + rate(Math.abs(value));
  const channels = [['total','AMS 合计'],['social','社交媒体'],['video','Shopee 短视频'],['live','Shopee 直播']];
  function external(label, path) {
    const a = el('a', label);
    a.href = portal + path;
    a.target = '_blank';
    a.rel = 'noreferrer';
    return a;
  }
  function panel(title, note) {
    const section = el('section', undefined, 'panel');
    section.append(el('h3', title), el('p', note));
    return section;
  }
  function grid(labels, records) {
    const table = el('table'), head = table.createTHead().insertRow(), body = table.createTBody();
    labels.forEach(label => head.append(el('th', label)));
    records.forEach(record => {
      const tr = body.insertRow();
      record.forEach((value, i) => {
        const td = tr.insertCell();
        td.dataset.label = labels[i];
        td.append(value instanceof Node ? value : document.createTextNode(String(value)));
      });
    });
    const wrap = el('div', undefined, 'ams-table');
    wrap.append(table);
    return wrap;
  }
  function product(row) {
    const link = external('', 'open_campaign/product_analytics/' + row.pid + '?item_id=' + row.pid);
    link.className = 'ams-product';
    if(row.cover) link.append(img(row.cover, ''));
    const words = el('span');
    words.append(el('b', row.zhName || row.name), el('small', row.pid + ' ↗'));
    link.append(words);
    return link;
  }
  function rateEvent(item) {
    return item ? rate(item.rate) + (item.status === 'Ongoing' ? '' : ' · ' + item.status) : '无公开佣金';
  }
  function render(report) {
    const content = $('ams-content');
    content.replaceChildren();
    if(!report.at) {
      $('ams-status').textContent = report.status?.error || '等待首次采集';
      return;
    }
    $('ams-status').textContent = '采集于 ' + report.at.slice(0,16).replace('T',' ') + ' WIB' +
      (report.status?.error ? ' · 最近采集异常：' + report.status.error : '');
    const sales = panel('全店 AMS 归因销售额', report.metricDay + ' · 印尼盾');
    const records = report.salesHistory[report.metricDay];
    sales.append(grid(['渠道','归因销售额','较前日'], channels.map(([key,name])=>[name,number(records[key].sales),change(records[key].change)])));
    const dates = Object.keys(report.salesHistory).sort().reverse();
    if(dates.length>1) {
      const details=el('details');
      details.append(el('summary','逐日销售额'),grid(['日期','合计','社交媒体','短视频','直播'],dates.map(d=>[d,...channels.map(([k])=>number(report.salesHistory[d][k].sales))])));
      sales.append(details);
    }
    const top = panel('站内销售额前十', '站内下单销售额 ' + report.rankDay + ' · 单品 AMS 确认订单 ' + report.metricDay + ' · 印尼盾');
    top.classList.add('ams-ranking');
    top.append(grid(['排名','商品','站内销售额','公开佣金','AMS 销售额','较前日','AMS 订单'],report.top.map((row,i)=>[
      i+1,product(row),number(row.shopSales),rate(report.rates[row.pid]?.rate),
      row.error ? '待补采' : row.ams?.unreported ? '无归因记录' : number(row.ams?.sales),
      row.previousSales === 0 ? '前日为 0' : change(row.salesChange),number(row.ams?.orders)
    ])));
    const rates = panel('公开佣金', '已设置 ' + Object.keys(report.rates).length + ' 款 · 未设置 ' + report.without + ' 款');
    if(report.events.length) {
      rates.append(grid(['首次观察到变更（WIB）','商品','调整前','调整后'],report.events.slice(-50).reverse().map(e=>[
        e.at.slice(0,16).replace('T',' '),e.name+' · '+e.pid,rateEvent(e.old),rateEvent(e.new)
      ])));
    } else rates.append(el('p','已建立佣金基线，暂无变更记录。'));
    const details=el('details');
    details.append(el('summary','查看全部公开佣金'),grid(['商品','商品 ID','佣金率','推广状态'],Object.entries(report.rates).sort((a,b)=>b[1].rate-a[1].rate).map(([pid,r])=>[r.name,pid,rate(r.rate),r.status])));
    rates.append(details);
    content.append(sales,top,rates);
  }
  window.loadAms = async () => {
    try {render(await request('/api/marketing/ams'));}
    catch(e) {$('ams-status').textContent = e.message;}
  };
})();
