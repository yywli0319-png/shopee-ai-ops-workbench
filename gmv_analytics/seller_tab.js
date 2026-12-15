function storePage(ids){
  const [pid,win,tab]=ids;
  return {ids,js:code=>pidEvent(pid,'js',win,tab,code),close:()=>pidEvent(pid,'close',win,tab,'')};
}
function openStorePage(url){
  const os=Application.currentApplication();
  os.includeStandardAdditions=true;
  for(const line of os.doShellScript('/bin/ps -axo pid=,comm=').split(/[\r\n]+/)){
    const match=line.match(/^\s*(\d+)\s+.*\/zhanfubrowser\.app\/Contents\/MacOS\/zhanfubrowser$/);
    if(!match)continue;
    const pid=Number(match[1]);
    const win=pidEvent(pid,'find','sample_store_id','0',"document.querySelector('.account-info .subaccount-name')?.textContent.trim()");
    if(win)return storePage([pid,win,pidEvent(pid,'open',win,'0',url)]);
  }
  throw Error('未找到已登录 sample_store_id 的印尼 Seller Centre 标签页');
}
