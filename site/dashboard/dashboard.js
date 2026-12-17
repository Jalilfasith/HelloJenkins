const API="/dashboard";
const $=(s)=>document.querySelector(s);
const content=$("#content");
let currentView="overview", refreshTimer, historyData=[];

const fmtBytes=(v)=>{if(!v&&v!==0)return "Unavailable";const u=["B","KB","MB","GB","TB"];let i=0,n=Number(v);while(n>=1024&&i<u.length-1){n/=1024;i++}return `${n.toFixed(i?1:0)} ${u[i]}`};
const fmtDuration=(s)=>{s=Number(s||0);const d=Math.floor(s/86400);if(d)return `${d}d ${Math.floor(s%86400/3600)}h`;const h=Math.floor(s/3600);if(h)return `${h}h ${Math.floor(s%3600/60)}m`;return `${Math.floor(s/60)}m`};
const esc=(v)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const utilClass=(v)=>v>85?"red":v>=70?"orange":"";

async function api(path){
  const r=await fetch(`${API}/api/monitoring/${path}`,{credentials:"same-origin"});
  if(r.status===401){openLogin();throw new Error("Authentication required");}
  if(!r.ok)throw new Error(`API request failed (${r.status})`);
  return r.json();
}
async function checkAuth(){
  try{await fetch(`${API}/api/monitoring/auth`,{credentials:"same-origin"}).then(r=>{if(!r.ok)throw 0});return true}catch{return false}
}
function openLogin(){const d=$("#login");if(!d.open)d.showModal()}

$("#loginForm").addEventListener("submit",async(e)=>{
  e.preventDefault();
  const fd=new FormData(e.target), body={username:fd.get("username"),password:fd.get("password")};
  const r=await fetch(`${API}/api/monitoring/login`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),credentials:"same-origin"});
  if(r.ok){$("#login").close();loadView()}else{$("#loginError").hidden=false;$("#loginError").textContent="Invalid administrator credentials"}
});
$("#logout").onclick=async()=>{await fetch(`${API}/api/monitoring/logout`,{method:"POST",credentials:"same-origin"});openLogin()};
$("#refresh").onclick=()=>loadView();
$("#collapse").onclick=()=>{$("#sidebar").classList.toggle("collapsed")};
$("#theme").onclick=()=>{const n=document.documentElement.dataset.theme==="light"?"":"light";document.documentElement.dataset.theme=n;localStorage.setItem("dashboard-theme",n)};
document.documentElement.dataset.theme=localStorage.getItem("dashboard-theme")||"";

document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>{document.querySelector(".active")?.classList.remove("active");b.classList.add("active");currentView=b.dataset.view;loadView()});

function card(title,body,span=3){return `<article class="card ${span===12?"full":span===6?"wide":""}"><h3>${title}</h3>${body}</article>`}
function metric(label,value,detail=""){return `<div class="metric">${value}<small>${detail}</small></div><div class="label">${label}</div>`}
function circle(value,label){return `<div class="circle" style="--value:${Math.max(0,Math.min(100,value||0))}"><span>${Math.round(value||0)}%</span></div><div class="label" style="text-align:center">${label}</div>`}
function unavailable(reason="Unavailable"){return `<div class="empty">${esc(reason)}</div>`}

async function loadView(){
  const authenticated=await checkAuth();if(!authenticated){openLogin();return}
  $("#loading").hidden=false;$("#error").hidden=true;
  try{
    if(currentView==="overview")await renderOverview();
    else if(["cpu","ec2","storage","docker","jenkins","pipelines","services","network","ssl","alerts"].includes(currentView))await renderNamed(currentView);
    else if(currentView==="logs")await renderLogs();
  }catch(e){$("#error").hidden=false;$("#error").textContent=e.message}
  finally{$("#loading").hidden=true;$("#updated").textContent=`Updated ${new Date().toLocaleTimeString()}`}
}
async function renderOverview(){
  const [d,h]=await Promise.all([api("overview"),api("history")]);historyData=h.history;
  $("#pageTitle").textContent="Overview";
  content.innerHTML=`<div class="grid">
    ${card("CPU Utilization",`<div class="grid" style="gap:8px"><div style="grid-column:span 7">${circle(d.cpu,"Current")}</div><div style="grid-column:span 5">${metric("Status",d.cpu>85?"Critical":d.cpu>=70?"Warning":"Healthy")}</div></div>`)}
    ${card("Memory Utilization",circle(d.memory,"RAM used")+`<div class="progress"><i class="${utilClass(d.memory)}" style="width:${d.memory}%"></i></div>`)}
    ${card("Disk Utilization",circle(d.disk,"Root filesystem")+`<div class="progress"><i class="${utilClass(d.disk)}" style="width:${d.disk}%"></i></div>`)}
    ${card("Server Uptime",metric("Running",fmtDuration(d.uptime_seconds)))}
    ${card("Host","<div class=\"metric\">"+esc(d.hostname)+"</div><div class=\"label\">EC2 hostname</div>",6)}
    ${card("Live History","<canvas id=\"overviewChart\"></canvas>",6)}
  </div>`;
  drawHistoryChart();
}

async function renderNamed(view){
  $("#pageTitle").textContent={ec2:"EC2 Information",cpu:"CPU & Memory",storage:"Storage",docker:"Docker",jenkins:"Jenkins",pipelines:"CI/CD Pipelines",services:"Running Services",network:"Network",ssl:"SSL Certificates",alerts:"Alerts"}[view];
  const d=await api(view);
  if(view==="ec2"){
    content.innerHTML=`<div class="grid">${card("Instance",metric("Instance ID",esc(d.instance_id||"Unavailable"))+metric("Instance name",esc(d.instance_name||"Unavailable")),6)}
      ${card("Compute",metric("Type",esc(d.instance_type||"Unavailable"))+metric("Architecture",esc(d.architecture||"Unavailable")),6)}
      ${card("Network",metric("Public IP",esc(d.public_ip||"Unavailable"))+metric("Private IP",esc(d.private_ip||"Unavailable")),6)}
      ${card("Location",metric("Region",esc(d.region||"Unavailable"))+metric("Availability zone",esc(d.availability_zone||"Unavailable")),6)}
      ${card("Operating System",metric("System",esc(d.operating_system||"Unavailable"))+metric("Kernel",esc(d.kernel_version||"Unavailable")),6)}
      ${card("Host",metric("Hostname",esc(d.hostname||"Unavailable"))+metric("Uptime",fmtDuration(d.uptime_seconds)),6)}
      ${card("Boot & Time",metric("Last boot",esc(d.last_boot_time||"Unavailable"))+metric("System time",esc(d.system_time||"Unavailable")),12)}</div>`;
  }else if(view==="cpu"){
    content.innerHTML=`<div class="grid">${card("CPU Utilization",circle(d.utilization,"Current")+`<div class="progress"><i class="${utilClass(d.utilization)}" style="width:${d.utilization}%"></i></div>`)}
      ${card("Available CPU",circle(d.available,"Available"),3)}
      ${card("Load Average",metric("1 / 5 / 15 min",esc(d.load_average?.join(" / ")||"Unavailable")),6)}
      ${card("CPU Cores","<div class=\"table-wrap\"><table><tr><th>Core</th><th>Utilization</th></tr>"+d.cores.map(c=>`<tr><td>${c.core}</td><td>${c.utilization}%</td></tr>`).join("")+"</table></div>",12)}
      ${card("Top CPU Processes","<div class=\"table-wrap\"><table><tr><th>PID</th><th>Name</th><th>CPU</th></tr>"+d.top_processes.map(p=>`<tr><td>${p.pid}</td><td>${esc(p.name)}</td><td>${p.cpu_percent||0}%</td></tr>`).join("")+"</table></div>",12)}</div>`;
  }else if(view==="storage"){
    const vm=d.breakdown||{};
    content.innerHTML=`<div class="grid">${card("Root Filesystem",circle(d.utilization,"Used")+`<div class="progress"><i class="${utilClass(d.utilization)}" style="width:${d.utilization}%"></i></div>${metric("Free",fmtBytes(d.free))}`,4)}
      ${card("Capacity",metric("Total",fmtBytes(d.total))+metric("Used",fmtBytes(d.used)),4)}
      ${card("Critical Paths",metric("/tmp free",fmtBytes(d.tmp?.free))+metric("/var used",fmtBytes(d.var?.used))+metric("Jenkins workspace",fmtBytes(d.jenkins_workspace)),4)}
      ${card("Storage Breakdown","<div class=\"table-wrap\"><table><tr><th>Category</th><th>Bytes</th></tr>"+Object.entries(vm).map(([k,v])=>`<tr><td>${esc(k.replaceAll("_"," "))}</td><td>${fmtBytes(v)}</td></tr>`).join("")+"</table></div>",6)}
      ${card("Mounted Filesystems","<div class=\"table-wrap\"><table><tr><th>Device</th><th>Mount</th><th>Type</th><th>Used</th></tr>"+d.mounted_filesystems.map(m=>`<tr><td>${esc(m.device)}</td><td>${esc(m.mountpoint)}</td><td>${esc(m.fstype)}</td><td>${m.percent}%</td></tr>`).join("")+"</table></div>",6)}</div>`;
  }else if(view==="docker"){
    content.innerHTML=`<div class="grid">${card("Docker Engine",`<span class="status-dot ${d.engine_status==="Running"?"":"red"}"></span>${esc(d.engine_status)}<div class="label">${esc(d.docker_version)}</div>`)}
      ${card("Containers",metric("Running",d.running_containers)+metric("Stopped",d.stopped_containers))}
      ${card("Images",metric("Total",d.total_images))}
      ${card("Volumes",metric("Total",d.docker_volumes))}
      ${card("Container Read-only View","<div class=\"table-wrap\"><table><tr><th>Name</th><th>Container ID</th><th>Image</th><th>Status</th><th>Ports</th></tr>"+d.containers.map(c=>`<tr><td>${esc(c.name)}</td><td>${esc(c.id)}</td><td>${esc(c.image)}</td><td>${esc(c.status)}</td><td>${esc(c.ports)}</td></tr>`).join("")+"</table></div>",12)}
      ${card("Storage Usage",`<pre>${esc(d.storage_usage||"Unavailable")}</pre>`,12)}</div>`;
  }else if(view==="jenkins"){
    content.innerHTML=`<div class="grid">${card("Jenkins Service",`<span class="status-dot ${d.service_status==="Running"?"":"red"}"></span>${esc(d.service_status)}<div class="label">${esc(d.api_status||"Unavailable")}</div>`)}
      ${card("Nodes",metric("Online",d.online_nodes??"Unavailable")+metric("Offline",d.offline_nodes??"Unavailable"))}
      ${card("Executors",metric("Total",d.total_executors??"Unavailable")+metric("Busy",d.busy_executors??"Unavailable"))}
      ${card("Jobs",metric("Total",d.total_jobs??"Unavailable")+metric("Running",d.running_jobs??"Unavailable"))}
      ${d.error?card("API Status",unavailable(d.error),12):card("Jenkins Dashboard","<a href=\"/jenkins/\" target=\"_blank\" style=\"color:var(--green)\">Open existing Jenkins dashboard ↗</a>",12)}</div>`;
  }else if(view==="pipelines"){
    content.innerHTML=`<div class="grid">${d.available?d.pipelines.map(p=>card(p.name,`<div class="stage-track"><span class="stage success">Checkout</span><span class="stage success">Validate</span><span class="stage success">Build</span><span class="stage running">Test</span><span class="stage waiting">Deploy</span><span class="stage">Verify</span></div>${metric("Success",p.success_percentage+"%")} ${metric("Failure",p.failure_percentage+"%")}<div class="table-wrap"><table><tr><th>Build</th><th>Result</th><th>Duration</th><th>Link</th></tr>${p.builds.map(b=>`<tr><td>#${b.number}</td><td>${esc(b.result||"Running")}</td><td>${fmtDuration(b.duration/1000)}</td><td><a style="color:var(--blue)" href="${esc(p.url)}${b.number}/" target="_blank">Open</a></td></tr>`).join("")}</table></div>`,12)).join(""):card("Pipeline API",unavailable(d.reason||"Unavailable"),12)}</div>`;
  }else if(view==="services"){
    content.innerHTML=`<div class="grid">${card("Linux Services","<input class=\"search\" id=\"serviceSearch\" placeholder=\"Search services\"><div class=\"table-wrap\"><table id=\"serviceTable\"><tr><th>Name</th><th>Description</th><th>Status</th><th>PID</th><th>Memory</th></tr>"+d.services.map(s=>`<tr><td>${esc(s.name)}</td><td>${esc(s.description)}</td><td><span class="status-dot ${s.status==="active"?"":"red"}"></span>${esc(s.status)}</td><td>${s.pid||"-"}</td><td>${fmtBytes(s.memory)}</td></tr>`).join("")+"</table></div>",12)}</div>`;
    $("#serviceSearch").oninput=e=>{const q=e.target.value.toLowerCase();document.queryAll=undefined;[...$("#serviceTable").rows].slice(1).forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q))};
  }else if(view==="network"){
    content.innerHTML=`<div class="grid">${card("Addresses",metric("Public IP",esc(d.public_ip))+metric("Private IP",esc(d.private_ip)),6)}
      ${card("Connections",metric("Active",d.active_connections)+metric("Listening ports",d.listening_ports.length),6)}
      ${card("Endpoints","<div class=\"table-wrap\"><table><tr><th>Endpoint</th><th>Port</th><th>Status</th><th>Response</th></tr>"+d.endpoints.map(e=>`<tr><td>${esc(e.name)}</td><td>${e.port}</td><td>${esc(e.status)}</td><td>${e.response_ms==null?"Unavailable":e.response_ms+" ms"}</td></tr>`).join("")+"</table></div>",12)}
      ${card("Interfaces","<div class=\"table-wrap\"><table><tr><th>Interface</th><th>Sent</th><th>Received</th></tr>"+d.interfaces.map(i=>`<tr><td>${esc(i.interface)}</td><td>${fmtBytes(i.bytes_sent)}</td><td>${fmtBytes(i.bytes_recv)}</td></tr>`).join("")+"</table></div>",12)}</div>`;
  }else if(view==="ssl"){
    content.innerHTML=`<div class="grid">${card("Certificate",`<span class="status-dot ${d.status==="Valid"?"":"red"}"></span>${esc(d.status)}<div class="label">${esc(d.reason||"")}</div>`,6)}
      ${d.status==="Valid"?card("Details",metric("Issuer",esc(d.issuer))+metric("Subject",esc(d.subject))+metric("Valid from",esc(d.not_before))+metric("Expires",esc(d.not_after)),6):""}</div>`;
  }else if(view==="alerts"){
    content.innerHTML=`<div class="grid">${card("Alert Center",d.alerts.length?d.alerts.map(a=>`<div class="alert ${esc(a.severity)}"><div class="severity">${esc(a.severity)}</div><div><strong>${esc(a.title)}</strong><div class="label">Measured ${esc(a.value)} · Threshold ${esc(a.threshold)} · ${esc(a.timestamp)}</div><div class="label">${esc(a.reason)}</div><div class="label">${esc(a.steps?.join("; "))}</div></div></div>`).join(""):"<div class=\"empty\">No active alerts</div>",12)}</div>`;
  }
}

async function renderLogs(){
  $("#pageTitle").textContent="System Logs";
  content.innerHTML=`<div class="grid">${card("System Logs","<input class=\"search\" id=\"logSearch\" placeholder=\"Search and filter redacted Docker logs\"><pre id=\"logBox\">Docker read-only logs viewer requires a Docker log endpoint.\nNo arbitrary shell commands are executed by this dashboard.</pre>",12)}</div>`;
  $("#logSearch").oninput=e=>{
    const q=e.target.value.toLower.replace(/[<>&]/g,"");
    $("#logBox").textContent=q?`Filtering read-only logs for: ${q}`:"Docker read-only logs viewer requires a Docker log endpoint.\nNo arbitrary shell commands are executed by this dashboard.";
  };
}

function drawHistoryChart(){
  const canvas=$("#overviewChart");if(!canvas)return;
  const ctx=canvas.getContext("2d"), rect=canvas.getBoundingRect?.()||{width:500,height:220};
  canvas.width=rect.width||500;canvas.height=220;ctx.clearRect(0,0,canvas.width,canvas.height);
  const points=historyData.length?historyData:[{cpu:0,memory:0,disk:0}];
  ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue("--line");
  ctx.beginPath();ctx.moveTo(35,180);ctx.lineTo(canvas.width-10,180);ctx.stroke();
  const series=[["cpu","#55a8ff"],["memory","#35d07f"],["disk","#ffb454"]];
  for(const [key,color] of series){ctx.strokeStyle=color;ctx.beginPath();points.forEach((p,i)=>{const x=35+i*(canvas.width-45)/Math.max(1,points.length-1),y=180-(p[key]/100)*150;i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()}
}
