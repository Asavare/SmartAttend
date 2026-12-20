(() => {
  'use strict';
  const role=document.getElementById('role');
  const identity=document.getElementById('identity');
  if(role && identity) {
    role.addEventListener('change', () => {
      document.getElementById('identity-label').textContent=role.value==='admin'?'Username':'Email address';
    });
    const password=document.getElementById('password'), toggle=document.getElementById('password-toggle');
    toggle.addEventListener('click',()=>{
      const show=password.type==='password';password.type=show?'text':'password';
      toggle.textContent=show?'Hide':'Show';toggle.setAttribute('aria-pressed',String(show));
    });
  }
  document.addEventListener('submit', e=>{
    const msg=e.submitter?.dataset.confirm || e.target.dataset.confirm;
    if(msg && !window.confirm(msg))e.preventDefault();
  });
  document.querySelectorAll('.directory-table').forEach(wrap=>{
    const table=wrap.querySelector('table'), tbody=table?.tBodies[0];
    if(!tbody || !tbody.rows.length)return;
    const rows=Array.from(tbody.rows);
    const search=document.createElement('input');
    search.type='search';search.placeholder='Search directory';search.setAttribute('aria-label','Search directory');
    const count=document.createElement('span');count.className='sa-directory-count';count.setAttribute('aria-live','polite');
    const previous=document.createElement('button'),next=document.createElement('button');
    [previous,next].forEach(b=>{b.type='button';b.className='sa-button sa-secondary';});
    previous.textContent='Previous';next.textContent='Next';
    const controls=document.createElement('div');controls.className='sa-directory-controls';controls.append(search,count,previous,next);wrap.before(controls);
    const items=rows.map(row=>({row,text:Array.from(row.cells).slice(0,-1).map(c=>c.textContent).join(' ').toLocaleLowerCase()}));
    let page=0;const size=25;
    function render(){
      const q=search.value.toLocaleLowerCase().trim(),matches=items.filter(x=>x.text.includes(q));
      const pages=Math.max(1,Math.ceil(matches.length/size));page=Math.max(0,Math.min(page,pages-1));
      const show=new Set(matches.slice(page*size,(page+1)*size).map(x=>x.row));
      rows.forEach(r=>r.hidden=!show.has(r));
      count.textContent=matches.length ? (page*size+1)+'–'+Math.min((page+1)*size,matches.length)+' of '+matches.length:'No matches';
      previous.disabled=page===0;next.disabled=page>=pages-1;
    }
    search.addEventListener('input',()=>{page=0;render()});previous.addEventListener('click',()=>{page--;render()});next.addEventListener('click',()=>{page++;render()});render();
  });
  document.querySelectorAll('input:not([type="hidden"]), select, textarea').forEach(el=>{
    if(!el.labels?.length && !el.getAttribute('aria-label') && el.name)
      el.setAttribute('aria-label',el.placeholder || el.name.replaceAll('_',' '));
  });
})();
