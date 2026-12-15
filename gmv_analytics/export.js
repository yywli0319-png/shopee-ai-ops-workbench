// Executed by macOS JavaScript for Automation, using the signed-in Seller Centre tab.
ObjC.import('Foundation')
function run(args) {
  const [start, end, period, expectedFile, reportType] = args
  const host = 'https://seller.shopee.co.id'
  const identity = "location.origin === 'https://seller.shopee.co.id' && document.querySelector('.account-info .subaccount-name')?.textContent.trim() === 'sample_store_id'"
  const page=openStorePage(host+'/portal/marketing/pas/index?type=new_cpc_homepage');
  const execute=javascript=>page.js(javascript);
  try {
    for(let attempt=0;attempt<50 && String(execute('Boolean('+identity+')'))!=='true';attempt++)delay(.4);
    if(String(execute('Boolean('+identity+')'))!=='true')throw Error('无法确认 sample_store_id 店铺');
    const key = '__cstoreExport_' + Date.now()
    const query = 'period=' + encodeURIComponent(period) + '&start_ts=' + start + '&end_ts=' + end + '&enable_hot_listing=false'
    const fetchCode = `(async () => {
      try {
        let response;
        if (${JSON.stringify(reportType || 'shop')} === 'product') {
          const params=new URLSearchParams({period:${JSON.stringify(period)},start_ts:${JSON.stringify(start)},end_ts:${JSON.stringify(end)},sort_by:'',acc:'false'});
          const created=await (await fetch('/api/mydata/v3/product/performance/export/?'+params)).json();
          const report=created.data;
          if(created.code!==0 || !report?.report_id || report.report_file_name!==${JSON.stringify(expectedFile)}) throw Error('平台未生成指定日期的商品表现报表');
          const query=new URLSearchParams({SPC_CDS:document.cookie.split('; ').find(s=>s.startsWith('SPC_CDS='))?.slice(8)||'',SPC_CDS_VER:'2',report_id:report.report_id});
          for(let attempt=0;attempt<30;attempt++){
            const state=await (await fetch('/api/v3/settings/get_report/?'+query)).json();
            if(state.code!==0) throw Error('商品表现导出状态读取失败');
            if(state.data?.status===2){
              if(state.data.parent_type!=='ps_product_performance' || state.data.user_name!=='sample_store_id' || state.data.report_file_name!==${JSON.stringify(expectedFile)}) throw Error('商品表现报表身份或日期不符');
              response=await fetch('/api/v3/settings/download_report/?'+query);
              break;
            }
            await new Promise(resolve=>setTimeout(resolve,1500));
          }
          if(!response) throw Error('商品表现导出未就绪');
        } else {
          response=await fetch('/api/mydata/v6/dashboard/export/?' + ${JSON.stringify(query)});
        }
        const name = response.headers.get('content-disposition') || '';
        if (!response.ok || !name.endsWith(${JSON.stringify(expectedFile)}) && !name.endsWith(${JSON.stringify(expectedFile + '"')})) throw Error('导出响应的店铺或日期不符，HTTP ' + response.status);
        const blob = await response.blob();
        const result = await new Promise((resolve,reject) => {const reader=new FileReader(); reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(blob)});
        window[${JSON.stringify(key)}] = {data:result};
      } catch (error) {window[${JSON.stringify(key)}] = {error:String(error.message)}}
    })(); 'started'`
    execute(fetchCode)
    try {
      for (let i = 0; i < 90; i++) {
        delay(1)
        const result = JSON.parse(execute('JSON.stringify(window[' + JSON.stringify(key) + '] || null)'))
        if (result?.error) throw Error(result.error)
        if (result?.data) return result.data
      }
      throw Error('等待 Shopee 生成日报超时')
    } finally {
      execute('delete window[' + JSON.stringify(key) + ']')
    }
  } finally {page.close()}
}
