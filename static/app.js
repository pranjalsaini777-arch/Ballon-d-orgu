const $ = s => document.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = v => `${Number(v)<0?'−':''}£${Math.abs(Number(v)).toFixed(1)}m`;
const pts = v => v == null ? '—' : `${Number(v).toFixed(1)} pts`;
const signed = v => `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(1)}`;
const CHIPS = {wildcard:'Wildcard',free_hit:'Free Hit',bench_boost:'Bench Boost',triple_captain:'Triple Captain'};
function readStore(k, fallback) { try { return JSON.parse(localStorage.getItem(k)) ?? fallback; } catch { return fallback; } }
function save(k,v) { try { localStorage.setItem(k,JSON.stringify(v)); } catch {} }
const defaults = {query:'',position:'ALL',club:'ALL',max:20,availability:'all',sort:'next_expected_points',page:0};
const state = {players:[],feed:null,team:null,result:null,preview:null,filter:{...defaults,...readStore('bd.filters',{})},loading:false};
function route(path, push=true) {
  const page = path === '/players' ? 'players' : 'team';
  if(push) history.pushState({},'',`/${page}`);
  $('#team-page').hidden = page !== 'team'; $('#players-page').hidden = page !== 'players';
  document.querySelectorAll('[data-page]').forEach(a => { a.classList.toggle('active',a.dataset.page===page); if(a.dataset.page===page) a.setAttribute('aria-current','page'); else a.removeAttribute('aria-current'); });
}
function crest(p) { return `<span class="crest"><span class="crest-fallback" ${p.crest_url?'hidden':''}>${esc(p.team||'—')}</span>${p.crest_url?`<img src="${esc(p.crest_url)}" alt="${esc(p.team_name||p.team)} crest" loading="lazy">`:''}</span>`; }
function enrich(p) { return {...state.players.find(x=>x.id===p.id),...p}; }
function fixtures(p) { return p.fixture?.length ? p.fixture.map(f=>`${esc(f.opponent)} (${f.home?'H':'A'})`).join(' / ') : 'No fixture'; }
function metric(p) { switch($('#metric').value) {case 'price':return money(p.price);case 'points':return p.points == null?'—':`${p.points} pts`;case 'projection':return pts(p.next_expected_points);default:return fixtures(p);} }
function tile(player, cap, vice, incoming=false) {
  if(!player) return '<div class="empty-slot">Missing player</div>';
  const p=enrich(player); const badge=[incoming?'IN':'',p.id===cap?'C':p.id===vice?'VC':''].filter(Boolean).join(' · ');
  return `<button class="player-tile ${incoming?'incoming':''}" data-player="${p.id}" aria-label="${esc(p.full_name||p.name)}, ${esc(p.team_name)}, ${esc(p.position)}${badge?`, ${badge}`:''}"><svg class="shirt ${p.position==='GK'?'gk':''}" viewBox="0 0 80 75" aria-hidden="true"><path d="m24 6 9-4q7 9 14 0l9 4 21 18-13 14-9-8v41H25V30l-9 8L3 24Z"/><path d="M33 2q7 16 14 0" fill="none"/></svg>${crest(p)}${badge?`<span class="tile-badge">${badge}</span>`:''}${p.status&&p.status!=='a'?'<span class="tile-badge flag">!</span>':''}<span class="nameplate">${esc(p.name)}</span><span class="tile-metric">${metric(p)}</span></button>`;
}
function summary(el, values) { $(el).innerHTML=values.map(([label,value])=>`<div><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join(''); }
function renderPitch() {
  if(!state.team)return;
  const team=state.team; let squad=team.players; let cap=squad.find(p=>p.is_captain)?.id; let vice=squad.find(p=>p.is_vice_captain)?.id;
  let starters=squad.filter(p=>p.saved_slot>=1&&p.saved_slot<=11).sort((a,b)=>a.saved_slot-b.saved_slot);
  let bench=squad.filter(p=>p.saved_slot>11).sort((a,b)=>a.saved_slot-b.saved_slot);
  let incoming=new Set();
  if(state.preview) {
    squad=team.players.map(p=>({...p}));
    for(const m of state.preview.moves) { const index=squad.findIndex(p=>p.id===m.out.id); if(index<0)continue; const old=squad[index]; squad[index]={...enrich(m.in),saved_slot:old.saved_slot,is_captain:old.is_captain,is_vice_captain:old.is_vice_captain}; incoming.add(m.in.id); }
    starters=squad.filter(p=>p.saved_slot<=11);bench=squad.filter(p=>p.saved_slot>11).sort((a,b)=>a.saved_slot-b.saved_slot);
    cap=squad.find(p=>p.is_captain)?.id;vice=squad.find(p=>p.is_vice_captain)?.id;
    if(state.preview.full && state.result.plan.lineups?.[0]) {
      const l=state.result.plan.lineups[0];starters=l.starters;bench=l.bench;cap=l.captain.id;vice=l.vice_captain.id;
    }
  }
  const hasSlots=starters.length>0;
  $('#lineup-label').textContent=state.preview?'Transfer preview · suggested XI':'Saved starting XI';
  if(state.preview&&!state.preview.full)$('#lineup-label').textContent='Transfer preview · saved slots';
  $('#formation').textContent=['DEF','MID','FWD'].map(pos=>starters.filter(p=>p.position===pos).length).join('–');
  $('#formation-rows').innerHTML=['GK','DEF','MID','FWD'].map(pos=>`<div class="formation-row" aria-label="${pos}">${starters.filter(p=>p.position===pos).map(p=>tile(p,cap,vice,incoming.has(p.id))).join('')||'<span class="muted">No saved player</span>'}</div>`).join('');
  $('#bench').innerHTML=Array.from({length:4},(_,i)=>`<div class="bench-slot"><span>${i===0?'GK':`Priority ${i}`}</span>${tile(bench[i],cap,vice,incoming.has(bench[i]?.id))}</div>`).join('');
  if(!hasSlots) $('#lineup-label').textContent='Saved lineup unavailable';
  $('#preview-banner').hidden=!state.preview;
  if(state.preview) { const last=state.preview.moves.at(-1);const hit=state.preview.moves.reduce((s,m)=>s+m.hit_cost,0);$('#preview-message').textContent=`Transfer preview · ${state.preview.moves.length} move(s) · ${money((last?.bank_after_tenths??team.bank_tenths)/10)} remaining · −${hit} pts · temporary app preview`; }
}
function renderTeam(team) {
  state.team=team; state.preview=null;
  $('#empty-team').hidden=true;$('#team-view').hidden=false;
  $('#team-name').textContent=team.team_name;
  $('#team-subtitle').textContent=`${team.player_name} · Entry ${team.entry_id} · GW${team.source_event} saved picks`;
  const history = team.chip_history || [];
  const lastGWChip = team.last_gameweek_chip;
  const latestChip = history.filter(c=>c.event < team.target_event).at(-1);
  const sourceChip = team.source_chip;
  $('#team-chip-heading').textContent = team.active_chip
    ? `GW${team.target_event} chip used: ${CHIPS[team.active_chip] || team.active_chip}`
    : lastGWChip ? `Last gameweek · GW${team.target_event-1}: ${CHIPS[lastGWChip] || lastGWChip} used`
    : sourceChip ? `GW${team.source_event} chip used: ${CHIPS[sourceChip] || sourceChip}`
    : latestChip ? `Last chip used: ${latestChip.label} · GW${latestChip.event}`
    : team.chip_history ? 'No chip use recorded in public history' : 'Chip history refreshing…';
  $('#team-chip-detail').textContent = team.active_chip && lastGWChip
    ? `Previous gameweek: ${CHIPS[lastGWChip]} used in GW${team.target_event-1}.`
    : team.restored_from_free_hit ? 'Free Hit has ended. The pitch shows your restored permanent squad.'
    : 'Confirmed public chip history. A chip activated before the next deadline may not be visible yet.';
  $('#team-state').textContent='Your imported squad';$('#team-status').textContent=`${team.players.length}/15 players`;
  summary('#team-summary',[['Available bank',money(team.bank)],['Free transfers left',team.free_transfers_remaining],['Made this GW',team.transfers_made],['Existing hits',`−${team.current_hit_cost} pts`]]);
  $('#team-warning').textContent=team.notes.join(' ');$('#team-warning').hidden=!team.notes.length;
  renderPitch();renderPlayers();
}
function card(m,index,extra=false) {
  const rank=extra?m.extra_rank:index+1;
  return `<article class="transfer-card"><div class="transfer-top"><span class="rank">Priority ${rank}${extra?' · optional':''}</span><span class="badge">${signed(m.net_gain)} pts estimated net gain</span></div><div class="transfer-pair"><div class="transfer-player">${tile(m.out)}<div><span class="move-label">OUT</span><strong>${esc(m.out.team_name)}</strong>${esc(m.out.position)} · Sell ${money(m.sell_price)}</div></div><div class="transfer-direction" aria-label="replaced by">→</div><div class="transfer-player">${tile(m.in)}<div><span class="move-label in">IN</span><strong>${esc(m.in.team_name)}</strong>${esc(m.in.position)} · Buy ${money(m.buy_price)}</div></div></div><div class="transfer-impact"><span>Net spend ${money(m.buy_price-m.sell_price)}</span><span>Bank after ${money(m.bank_after_tenths/10)}</span><span class="${m.hit_cost?'hit':'gain'}">Hit −${m.hit_cost} pts${extra?` · cumulative −${m.cumulative_hit_cost} pts`:''}</span></div><p>${esc(m.reason)}</p><div class="transfer-actions"><button class="button secondary" data-preview="${index}" data-extra="${extra}">${extra?'Preview through this move':'Preview transfer'}</button><button class="button secondary" data-player="${m.in.id}">View details</button></div></article>`;
}
function renderPlan(result) {
  state.result=result;state.preview=null;
  const plan=result.plan;
  $('#plan-description').textContent=`${plan.lineups.length}-gameweek estimates · GW${result.horizon_gameweeks[0]?.id} onwards. Moves are ranked in execution priority.`;
  $('#plan-status').textContent=`${CHIPS[result.selected_chip]||'Regular transfers'} · No changes sent to FPL`;
  $('#plan-error').hidden=true;
  summary('#plan-summary',[['Main plan moves',plan.transfers.length],['Estimated net gain',`${signed(plan.net_gain)} pts`],['New hit cost',`−${plan.hit_cost} pts`],['Bank after plan',money(plan.bank_after_tenths/10)]]);
  $('#main-plan-title').textContent=['wildcard','free_hit'].includes(result.selected_chip)?`${CHIPS[result.selected_chip]} transfer plan`:'Within your free transfers';
  $('#transfer-list').innerHTML=plan.transfers.length?plan.transfers.map((m,i)=>card(m,i)).join(''):'<p class="empty-result">No suitable transfers found for your current settings. Keep your free transfers or compare the optional moves below.</p>';
  $('#preview-plan').hidden=!plan.lineups.length;$('#preview-plan').textContent=plan.transfers.length?'Preview main plan':'Preview suggested XI';
  const extras=plan.extra_transfers||[];$('#extra-section').hidden=!extras.length;$('#extra-note').textContent=plan.extra_transfer_note;
  $('#extra-transfers').innerHTML=extras.map((m,i)=>card(m,i,true)).join('');
  document.querySelectorAll('#chip-choice option').forEach(o=>{if(!['none','auto'].includes(o.value))o.disabled=!result.chip_advice.chip_state[o.value]&&o.value!==result.team.active_chip;});
  $('#chip-options').innerHTML=result.chip_advice.chip_options.map(o=>`<div class="chip-option"><strong>${esc(o.label)}${o.chip===result.chip_advice.recommended_chip?' · recommended':''}</strong><span>${o.available?pts(o.estimated_gain):'Unavailable'}</span><p>${esc(o.reason)}</p></div>`).join('');
  renderPitch();
}
function showPreview(moves,full=false) { state.preview={moves,full};renderPitch();$('#pitch').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'}); }
async function fetchJson(url) { const r=await fetch(url);const d=await r.json();if(!r.ok)throw new Error(d.detail||'FPL data could not be loaded. Try again.');return d; }
async function requestTeam(entry, refresh=false) {
  if(state.loading)return;state.loading=true;
  $('#entry-submit').disabled=true;$('#refresh-plan').disabled=true;$('#entry-message').textContent='Refreshing your squad…';
  if(state.result) {$('#plan-status').textContent='Previous recommendations · refreshing…';$('#transfer-list').classList.add('loading');}
  try {
    const team=await fetchJson(`/api/team/${encodeURIComponent(entry)}`);
    state.result=null;renderTeam(team);save('bd.entry',entry);save('bd.team',team);$('#entry-message').textContent='Your team is ready.';
    $('#transfer-list').innerHTML='<div class="empty-result">Calculating transfer priorities…</div>';$('#extra-section').hidden=true;$('#plan-summary').innerHTML='';$('#chip-options').innerHTML='';$('#preview-plan').hidden=true;
    await requestPlan(entry,refresh?$('#chip-choice').value:'none');
  } catch(error){$('#entry-message').textContent=error.message;if(state.result)$('#plan-status').textContent='Previous recommendations · squad refresh failed';}
  finally{state.loading=false;$('#entry-submit').disabled=false;$('#refresh-plan').disabled=false;$('#transfer-list').classList.remove('loading');}
}
async function requestPlan(entry,chip) {
  $('#plan-status').textContent='Calculating five-gameweek plan…';
  try {const result=await fetchJson(`/api/team/${entry}/recommendations?chip=${encodeURIComponent(chip)}`);renderTeam(result.team);renderPlan(result);save('bd.team',result.team);save('bd.result',result);}
  catch(error){$('#plan-error').hidden=false;$('#plan-error').textContent=`Recommendations unavailable: ${error.message} Use Recalculate plan to retry.`;$('#plan-status').textContent='Recommendation refresh failed';if(!state.result)$('#transfer-list').innerHTML='';}
}
function filteredPlayers() {
  const f=state.filter,q=f.query.trim().toLowerCase();
  return state.players.filter(p=>(f.position==='ALL'||p.position===f.position)&&(f.club==='ALL'||String(p.team_id)===f.club)&&p.price<=Number(f.max||20)&&(!q||`${p.name} ${p.full_name} ${p.team} ${p.team_name}`.toLowerCase().includes(q))&&(f.availability==='all'||(f.availability==='flagged'?p.status!=='a':p.status==='a'))).sort((a,b)=>(Number(b[f.sort])||0)-(Number(a[f.sort])||0)||a.name.localeCompare(b.name));
}
function renderPlayers() {
  const players=filteredPlayers(),f=state.filter;const pages=Math.max(1,Math.ceil(players.length/30));f.page=Math.min(Math.max(0,f.page),pages-1);
  const owned=new Set(state.team?.players.map(p=>p.id)||[]);
  $('#filter-summary').textContent=`${players.length} matches · ${f.position==='ALL'?'all positions':f.position} · maximum ${money(f.max)}${f.query?` · search “${f.query}”`:''}${f.club!=='ALL'?` · ${$('#club').selectedOptions[0]?.textContent||''}`:''}${f.availability!=='all'?` · ${f.availability==='a'?'available':'flagged'}`:''}`;
  $('#player-rows').innerHTML=players.slice(f.page*30,(f.page+1)*30).map(p=>`<tr><td><button class="pool-player" data-player="${p.id}">${crest(p)}<div><strong>${esc(p.name)}</strong><small>${esc(p.team_name)}</small>${owned.has(p.id)?'<small class="owned">In your team</small>':''}</div></button></td><td data-label="Position">${esc(p.position)}</td><td data-label="Price">${money(p.price)}</td><td data-label="Fixture">${fixtures(p)}</td><td data-label="Status">${p.status==='a'?'Available':p.status==='d'?'Doubtful':'Unavailable'}</td><td data-label="GW estimate">${pts(p.next_expected_points)}</td><td data-label="Top-100 owned">${p.elite_ownership==null?'—':`${p.elite_ownership}%`}</td></tr>`).join('')||'<tr><td colspan="7" class="empty-cell">No players match these filters. Use Reset filters to see the full pool.</td></tr>';
  $('#result-count').textContent=`Page ${f.page+1} of ${pages} · ${players.length} players`;
  $('#previous').disabled=f.page===0;$('#next').disabled=f.page>=pages-1;save('bd.filters',f);
}
async function loadPlayers() {
  try {
    const feed=await fetchJson('/api/players');state.feed=feed;state.players=feed.players;
    $('#gw-number').textContent=`GW${feed.gameweek.id}`;$('#deadline').textContent=feed.gameweek.deadline?new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Kolkata'}).format(new Date(feed.gameweek.deadline))+' IST':'No deadline announced';
    $('#feed-status').textContent='FPL data updated '+new Date(feed.updated_at).toLocaleTimeString();$('#feed-status').classList.add('live');$('#pool-total').textContent=`${feed.players.length} players`;
    const clubs=[...new Map(feed.players.map(p=>[p.team_id,p])).values()].sort((a,b)=>a.team_name.localeCompare(b.team_name));$('#club').innerHTML='<option value="ALL">All clubs</option>'+clubs.map(p=>`<option value="${p.team_id}">${esc(p.team_name)}</option>`).join('');$('#club').value=state.filter.club;
    const elite=feed.elite_status;$('#elite-note').textContent=elite?.available?`Top-100 ownership: ${elite.managers} overall managers · GW${elite.gameweek} saved squads · ${elite.stale?'snapshot needs refresh':'collected '+new Date(elite.collected_at).toLocaleDateString()}.`:'Top-100 manager data is currently unavailable.';
    renderPlayers();if(state.team)renderPitch();
  }catch(error){$('#feed-status').textContent='FPL feed unavailable';$('#deadline').textContent='Refresh to retry';$('#player-rows').innerHTML=`<tr><td colspan="7">${esc(error.message)}</td></tr>`;}
}
function details(id) {
  const p=enrich(state.team?.players.find(p=>p.id===id)||state.result?.plan.transfers.flatMap(m=>[m.in,m.out]).find(p=>p.id===id)||state.players.find(p=>p.id===id)||{id});
  $('#player-detail').innerHTML=`${crest(p)}<h2 id="detail-name">${esc(p.full_name||p.name)}</h2><p class="muted">${esc(p.team_name)} · ${esc(p.position)}</p><div class="detail-stats">${[['Price',money(p.price)],['GW estimate',pts(p.next_expected_points)],['Form',p.form??'—'],['Season points',p.points??'—'],['Top-100 owned',p.elite_ownership==null?'—':p.elite_ownership+'%'],['Next fixture',fixtures(p)]].map(([k,v])=>`<div><span>${esc(k)}</span><strong>${k==='Next fixture'?v:esc(v)}</strong></div>`).join('')}</div><p>${esc(p.news||'No availability update reported.')}</p><p class="muted">Point estimates are forecasts for GW${state.feed?.gameweek.id||state.team?.target_event||'—'}.</p>`;
  $('#player-dialog').showModal();
}
document.addEventListener('error',e=>{if(e.target.matches?.('.crest img')){e.target.hidden=true;e.target.previousElementSibling.hidden=false;}},true);
document.addEventListener('click',e=>{
  const nav=e.target.closest('[data-page]');if(nav){e.preventDefault();route(nav.getAttribute('href'));return;}
  const p=e.target.closest('[data-player]');if(p){details(Number(p.dataset.player));return;}
  const preview=e.target.closest('[data-preview]');if(preview&&state.result){const i=Number(preview.dataset.preview),plan=state.result.plan;showPreview(preview.dataset.extra==='true'?[...plan.transfers,...plan.extra_transfers.slice(0,i+1)]:plan.transfers.slice(0,i+1));}
});
window.addEventListener('popstate',()=>route(location.pathname,false));
$('#entry-form').addEventListener('submit',e=>{e.preventDefault();const entry=$('#entry-id').value.trim();if(!/^\d+$/.test(entry)||Number(entry)<=0){$('#entry-message').textContent='Enter a positive numeric FPL entry ID.';return;}$('#chip-choice').value='none';requestTeam(entry);});
$('#refresh-plan').addEventListener('click',()=>state.team&&requestTeam(state.team.entry_id,true));
$('#metric').addEventListener('change',()=>{renderPitch();if(state.result) {$('#transfer-list').innerHTML=state.result.plan.transfers.map((m,i)=>card(m,i)).join('')||'<p class="empty-result">No suitable transfers found for your current settings.</p>';$('#extra-transfers').innerHTML=(state.result.plan.extra_transfers||[]).map((m,i)=>card(m,i,true)).join('');}});
$('#exit-preview').addEventListener('click',()=>{state.preview=null;renderPitch();});
$('#preview-plan').addEventListener('click',()=>state.result&&showPreview(state.result.plan.transfers,true));
$('#close-dialog').addEventListener('click',()=>$('#player-dialog').close());
for(const [id,key] of [['search','query'],['position','position'],['club','club'],['max-price','max'],['availability','availability'],['sort','sort']]) {
  $('#'+id).value=state.filter[key];$('#'+id).addEventListener(id==='search'||id==='max-price'?'input':'change',e=>{state.filter[key]=e.target.value;state.filter.page=0;renderPlayers();});
}
$('#previous').addEventListener('click',()=>{state.filter.page--;renderPlayers();});$('#next').addEventListener('click',()=>{state.filter.page++;renderPlayers();});
$('#reset-filters').addEventListener('click',()=>{state.filter={...defaults};for(const [id,key] of [['search','query'],['position','position'],['club','club'],['max-price','max'],['availability','availability'],['sort','sort']])$('#'+id).value=state.filter[key];renderPlayers();});
route(location.pathname,false);
const savedTeam=readStore('bd.team',null);if(savedTeam){renderTeam(savedTeam);$('#entry-message').textContent='Last loaded squad · refresh before using recommendations.';$('#entry-id').value=savedTeam.entry_id;}
loadPlayers().then(()=>{if(savedTeam)requestTeam(savedTeam.entry_id,true);});

$('#clear-team').addEventListener('click',()=>{if(state.loading)return;state.team=null;state.result=null;state.preview=null;for(const k of ['bd.team','bd.result','bd.entry']){try{localStorage.removeItem(k);}catch{}}$('#team-view').hidden=true;$('#empty-team').hidden=false;$('#entry-id').value='';$('#entry-message').textContent='Enter your public FPL entry ID to load a squad.';renderPlayers();});
