(() => {
  'use strict';
  const root=document.getElementById('p9-calculator');
  if(root){
    const target=document.getElementById('p9-target'),answer=document.getElementById('p9-answer');
    const attended=Number(root.dataset.attended),eligible=Number(root.dataset.eligible);
    function calc(){
      const t=Number(target.value);
      if(!target.value||!Number.isInteger(t)||t<1||t>99){answer.textContent='Choose a target from 1 to 99%.';return;}
      if(!eligible){answer.textContent='No eligible recorded periods yet. Attend future periods to establish your rate.';return;}
      const needed=Math.max(0,Math.ceil((t*eligible-100*attended)/(100-t)));
      answer.textContent=needed===0?'Already at or above the target.':'Attend the next '+needed+' eligible subject period'+(needed===1?'':'s')+' consecutively to reach '+t+'%.';
    }
    target.addEventListener('input',calc);calc();
  }
  const form=document.getElementById('p9-register-form');
  if(!form)return;
  const rows=Array.from(form.querySelectorAll('[data-register-row]'));
  const labels=['Present','Absent','Late','Excused','Unmarked'];
  let dirty=false;
  function update(){
    const counts=Object.fromEntries(labels.map(k=>[k,0]));
    rows.forEach(row=>{
      const field=row.querySelector('select'), status=field.value||'Unmarked';
      counts[status]++;
      row.querySelectorAll('[data-status]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.status===field.value)));
    });
    labels.forEach(k=>document.querySelector('[data-p9-count="'+k+'"]').textContent=counts[k]);
    document.getElementById('p9-progress').textContent=(rows.length-counts.Unmarked)+' of '+rows.length+' students marked';
  }
  function choose(row,status){
    row.querySelector('select').value=status;dirty=true;update();
  }
  rows.forEach(row=>{
    const field=row.querySelector('select'),buttons=row.querySelector('.p9-status-buttons');
    buttons.hidden=false;field.hidden=true;
    field.required=false;
    buttons.querySelectorAll('button').forEach(btn=>btn.addEventListener('click',()=>choose(row,btn.dataset.status)));
    buttons.addEventListener('keydown',e=>{
      const key=e.key.toLowerCase(),status={p:'Present',a:'Absent',l:'Late',e:'Excused'}[key];
      if(status&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();choose(row,status);}
    });
  });
  document.getElementById('p9-all-present').addEventListener('click',()=>{
    rows.forEach(row=>{const field=row.querySelector('select');if(!field.value){field.value='Present';dirty=true;}});
    update();
  });
  const search=document.getElementById('p9-student-search');
  search.addEventListener('input',()=>{const q=search.value.toLocaleLowerCase().trim();rows.forEach(row=>{row.hidden=!row.dataset.search.toLocaleLowerCase().includes(q);});});
  form.addEventListener('submit',e=>{
    const unmarked=rows.find(r=>!r.querySelector('select').value);
    if(unmarked){e.preventDefault();search.value='';rows.forEach(r=>r.hidden=false);unmarked.querySelector('button').focus();document.getElementById('p9-progress').textContent='Mark every student before saving.';return;}
    dirty=false;
  });
  document.getElementById('p9-date').addEventListener('submit',e=>{
    if(dirty&&!confirm('Discard unsaved changes?'))e.preventDefault();else dirty=false;
  });
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  update();
})();
