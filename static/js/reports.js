(() => {
  'use strict';
  const raw = document.getElementById('report-chart-data');
  if (!raw) return;
  const data = JSON.parse(raw.dataset.report);
  const period = document.getElementById('period');
  const start = document.getElementById('start');
  const end = document.getElementById('end');
  const dateString = d => d.toISOString().slice(0, 10);
  period.addEventListener('change', () => {
    if (period.value === 'custom') return;
    const now = new Date(data.today + 'T00:00:00Z');
    end.value = data.today;
    if (period.value === 'weekly') now.setUTCDate(now.getUTCDate() - 6);
    if (period.value === 'monthly') now.setUTCDate(1);
    start.value = dateString(now);
  });
  [start,end].forEach(el => el.addEventListener('change', () => period.value = 'custom'));
  const donut = document.getElementById('status-chart');
  if (donut) {
    const ctx = donut.getContext('2d');
    const cx = 110, cy = 110, radius = 82;
    let angle = -Math.PI/2;
    data.statuses.forEach((status,i) => {
      const count = data.summary.counts[status];
      if (count === 0) return;
      const next = angle + count/data.summary.total*2*Math.PI;
      ctx.beginPath();ctx.arc(cx,cy,radius,angle,next);ctx.lineWidth=27;
      ctx.strokeStyle=data.colors[i];ctx.stroke();angle=next;
    });
    ctx.fillStyle='#182230';ctx.font='bold 25px system-ui';ctx.textAlign='center';
    ctx.fillText(data.summary.total.toLocaleString(),cx,cy+4);
    ctx.fillStyle='#64748b';ctx.font='12px system-ui';ctx.fillText('records',cx,cy+23);
  }
  const trend = document.getElementById('trend-chart');
  if (!trend) return;
  function draw(){
    const width = Math.max(280,trend.clientWidth), height=220, scale=window.devicePixelRatio||1;
    trend.width=width*scale; trend.height=height*scale;
    const ctx=trend.getContext('2d');ctx.scale(scale,scale);
    const left=42,right=12,top=12,bottom=31,w=width-left-right,h=height-top-bottom;
    const values=data.trend; const stamp=s=>Date.parse(s+'T00:00:00Z')/86400000;
    const first=stamp(values[0].label),last=stamp(values[values.length-1].label);
    const x=s=>left+(last===first?w/2:(stamp(s)-first)*w/(last-first));
    const y=v=>top+(100-v)*h/100;
    ctx.font='11px system-ui';ctx.textAlign='right';ctx.fillStyle='#64748b';ctx.lineWidth=1;
    [0,25,50,75,100].forEach(v=>{ctx.strokeStyle='#e4eaf2';ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(width-right,y(v));ctx.stroke();ctx.fillText(v+'%',left-5,y(v)+4)});
    // Missing days and undefined rates break the line instead of inventing zeroes.
    ctx.strokeStyle='#315b87';ctx.lineWidth=2.4;
    let prior=null;
    values.forEach(v=>{
      if(v.rate===null){prior=null;return;}
      if(prior && stamp(v.label)-stamp(prior.label)===1){ctx.beginPath();ctx.moveTo(x(prior.label),y(prior.rate));ctx.lineTo(x(v.label),y(v.rate));ctx.stroke();}
      ctx.beginPath();ctx.fillStyle='#315b87';ctx.arc(x(v.label),y(v.rate),3.5,0,2*Math.PI);ctx.fill();prior=v;
    });
    ctx.fillStyle='#64748b';ctx.textAlign='center';
    const indexes=[...new Set([0,Math.floor((values.length-1)/2),values.length-1])];
    let previousX=-100;
    indexes.forEach(i=>{const px=x(values[i].label);if(px-previousX<50)return;
      ctx.fillText(values[i].label.slice(5),Math.max(22,Math.min(width-22,px)),height-8);previousX=px});
  }
  draw();window.addEventListener('resize',draw);
})();
