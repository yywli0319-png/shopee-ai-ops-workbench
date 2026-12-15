// Runs in the C-store Seller Centre tab. Submission is a separate, verified step.
window.midnightVoucher = (() => {
  const inputs = () => [...document.querySelectorAll('input')];
  const visible = e => e.offsetWidth > 0;
  function button(text, parent = document) {
    const matches = [...parent.querySelectorAll('button')].filter(b =>
      visible(b) && !b.disabled && b.innerText.trim() === text &&
      (parent !== document || !b.closest('[role=tooltip],.eds-react-modal')));
    if (matches.length !== 1) throw Error('未找到唯一按钮 ' + text);
    return matches[0];
  }
  function fill(index, value) {
    const input = inputs()[index];
    if (!input || input.type !== 'text') throw Error('优惠券表单已变化');
    input.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, String(value));
    input.dispatchEvent(new Event('input', {bubbles:true}));
    input.dispatchEvent(new Event('change', {bubbles:true}));
    input.blur();
  }
  function fields(v) {
    if (!document.body.innerText.includes('Product Voucher') ||
        !document.body.innerText.includes('Fix Amount')) throw Error('请使用英文版固定金额商品券表单');
    fill(0, v.name); fill(1, v.code.slice(4)); fill(7, v.discount);
    fill(8, v.minimum); fill(9, v.quantity);
  }
  function day(root, iso) {
    const date = new Date(iso+'T12:00:00Z');
    const month = date.toLocaleString('en-US',{month:'short', timeZone:'UTC'});
    const heading = root.querySelector('.date-box');
    if (!heading || !heading.innerText.replace(/\s/g,'').includes(month+date.getUTCFullYear())) return false;
    const days = [...root.querySelectorAll('.eds-react-date-picker__table-cell')];
    const choice = days.find(e=>visible(e) && e.innerText === String(date.getUTCDate()));
    if (!choice) throw Error('目标日期不可选');
    choice.click(); return true;
  }
  function search(title) {
    const modal = [...document.querySelectorAll('.eds-react-modal')].find(visible);
    const input = modal?.querySelector('input[type=text]');
    if (!input) throw Error('未找到商品搜索框');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,title);
    input.dispatchEvent(new Event('input',{bubbles:true}));
    button('Search', modal).click();
  }
  function pickProduct(pid) {
    const row = [...document.querySelectorAll('tr')].find(r => visible(r) &&
      r.innerText.split(/\s+/).includes(String(pid)));
    if (!row) return false;
    const checkbox = row.querySelector('input[type=checkbox]');
    if (!checkbox || checkbox.disabled) throw Error('该商品当前不可选');
    if (!checkbox.checked) checkbox.click();
    button('Confirm', document.querySelector('.eds-react-modal__footer-buttons')).click();
    return true;
  }
  function verify(v) {
    const stamp = (day,time) => day.split('-').reverse().join('-')+' '+time;
    const expected = [v.name, v.code.slice(4), stamp(v.date,v.fromTime), stamp(v.endDate,v.toTime), false,
      true,false,String(v.discount),String(v.minimum),String(v.quantity),'1',true,false];
    const values = inputs().slice(0,13).map(e=>['checkbox','radio'].includes(e.type)?e.checked:e.value);
    if (JSON.stringify(values)!==JSON.stringify(expected) ||
        !document.body.innerText.includes('1 product(s) selected') ||
        ![...document.querySelectorAll('tr')].some(r=>visible(r)&&r.innerText.includes(v.title)))
      throw Error('提交前核对失败，请重新检查商品、时段或金额');
    return true;
  }
  return {fields, button, day, pickProduct, search, verify};
})();
