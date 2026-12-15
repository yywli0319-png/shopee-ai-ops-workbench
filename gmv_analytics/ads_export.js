// Collect native Product Ads CSVs from the signed-in C-store export menu.
function run(args){
  const [day,only,mode]=args, start=Date.parse(day+'T00:00:00+07:00')/1000;
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!Number.isFinite(start))throw Error('日期无效');
  if(!['overall','group','shop'].includes(only))throw Error('每次只允许生成一种报表，请通过 ads.py 运行');
  const human=day.split('-').reverse().join('/'), period=human+'-'+human;
  const host='https://seller.shopee.co.id', path='/portal/marketing/pas/index';
  const identity="location.origin==='https://seller.shopee.co.id' && document.querySelector('.account-info .subaccount-name')?.textContent.trim()==='sample_store_id'";
  const tab=openStorePage(host+path+'?from='+start+'&to='+(start+86399)+'&group=custom&type=new_cpc_homepage');
  const js=javascript=>tab.js(javascript);
  function wait(fn,seconds,msg){for(let i=0;i<seconds*2;i++){const v=fn();if(v)return v;delay(.5)}throw Error(msg)}
  try{
    wait(()=>String(js("Boolean(("+identity+")&&document.querySelector('[data-testid=export-data-dropdown-trigger]')&&document.body.innerText.includes("+JSON.stringify(human.slice(0,5)+' - '+human.slice(0,5)+' (GMT+7)')+"))"))==='true',45,'广告后台日期或店铺未就绪 '+day);
    const files={};
    for(const [kind,label] of [['overall','Overall Ads Data'],['shop','Shop GMV Max Detailed Data'],['group','All Ad Group Data']]){
      if(only && kind!==only)continue;
      const prefix={overall:'Shopee-Ads-Overall-Data',group:'Shopee-Ads-All-Ad-Group-Data',shop:'Shop GMV MAX-Detail-Data'}[kind];
      const expectedName=(prefix+'-'+period+'.csv').toLowerCase();
      const listRequest="performance.getEntriesByType('resource').find(e=>new URL(e.name).pathname.endsWith('/export_job/list_homepage_result/'))?.name";
      wait(()=>String(js("Boolean("+listRequest+")"))==="true",12,'平台报表历史未加载');
      js(`void (async()=>{try{
        const data=await (await fetch(${listRequest})).json();
        if(data.code!==0||!Array.isArray(data.data))throw Error('平台报表列表不可用');
        window.__workbenchJobs=data.data.filter(x=>x.file_name?.toLowerCase()===${JSON.stringify(expectedName)}).map(x=>({id:x.export_id,status:x.status}));
      }catch(e){window.__workbenchJobs={error:e.message}}})();'started'`);
      const jobs=wait(()=>JSON.parse(js('JSON.stringify(window.__workbenchJobs||null)')),12,'读取报表历史超时');
      if(jobs.error)throw Error(jobs.error);
      const excluded=mode==='refresh'?jobs.map(x=>x.id):[];
      if(mode==='refresh'||!jobs.some(x=>['success','pending','processing'].includes(x.status))){
        js("document.querySelector('[data-testid=export-data-dropdown-trigger]').click()");
        delay(.3);
        const selected=js("(()=>{const e=[...document.querySelectorAll('[data-testid=export-data-dropdown-item]')].find(n=>n.textContent.trim().startsWith("+JSON.stringify(label)+"));if(!e)return false;e.click();return true})()");
        if(String(selected)!=='true')throw Error('找不到导出 '+label);
        if(kind!=='overall'){
          wait(()=>String(js("(()=>{const modal=[...document.querySelectorAll('.eds-modal')].find(e=>e.offsetWidth && e.innerText.includes('Are you sure you want to Export') && e.innerText.includes("+JSON.stringify(label)+"));const b=modal&&[...modal.querySelectorAll('button')].find(e=>e.innerText.trim()==='Confirm');if(!b)return false;b.click();return true})()"))==='true',8,'未找到导出确认 '+label);
        }
      }
      js(`void (async()=>{
        try{
          const list=performance.getEntriesByType('resource').find(e=>new URL(e.name).pathname.endsWith('/export_job/list_homepage_result/'));
          if(!list)throw Error('导出列表未加载');
          for(let i=0;i<50;i++){
            const j=await (await fetch(list.name)).json();
            const match=j.data?.find(x=>x.status==='success'&&!${JSON.stringify(excluded)}.includes(x.export_id)&&x.file_name?.toLowerCase()===${JSON.stringify(expectedName)});
            if(match){
              const lookup=new URL(list.name);lookup.pathname='/api/pas/v1/report/export_job/get_download_url/';
              const ready=await (await fetch(lookup,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({export_id:match.export_id})})).json();
              if(ready.code!==0 || !ready.data?.download_url)throw Error('无法取得官方报表链接');
              const url=new URL(ready.data.download_url,location.origin);
              if(url.origin!==location.origin)throw Error('下载地址不属于本店后台');
              const r=await fetch(url);
              if(!r.ok)throw Error('下载失败 '+r.status);
              window.__dailyAdFile={name:match.file_name,data:await r.text()};return;
            }
            await new Promise(r=>setTimeout(r,800));
          }
          throw Error('等待导出超时 '+${JSON.stringify(label)}+' '+${JSON.stringify(day)});
        }catch(e){window.__dailyAdFile={error:e.message}}
      })();'started'`);
      const file=wait(()=>JSON.parse(js('JSON.stringify(window.__dailyAdFile||null)')),55,'导出响应超时');
      js('delete window.__dailyAdFile');
      if(file.error)throw Error(file.error);
      files[kind]=file;
    }
    return JSON.stringify(files);
  }finally{tab.close()}
}
