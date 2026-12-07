// Handwritten-notes page: upload, read, show regions and crops, review. Approval/typing come from ui.js.
let notesImg = null;   // the stored upright image, for crops

async function sendFile(f) {
  if (!f || !f.type.startsWith('image/')) { st('That is not an image.'); return }
  const fd = new FormData(); fd.append('file', f);
  const r = await call('/api/notes/extract', { method: 'POST', body: fd }, 'Reading the handwriting… about 10 s');
  showNotes(r);
}

function cropEl(roi, h = 34) {
  const s = document.createElement('span'); s.className = 'crop';
  if (!roi.box || !notesImg) return s;
  const [x, y, w, hh] = roi.box, W = notesImg.naturalWidth, H = notesImg.naturalHeight, k = h / (hh * H);
  s.style.width = Math.min(220, w * W * k) + 'px';
  s.style.backgroundImage = `url(${notesImg.src})`;
  s.style.backgroundSize = `${W * k}px ${H * k}px`;
  s.style.backgroundPosition = `${-x * W * k}px ${-y * H * k}px`;
  return s;
}

function hot(key, on) {
  document.querySelectorAll(`[data-r="${key}"]`).forEach(e => e.classList.toggle('hot', on));
}

function showNotes(r) {
  cur = r;
  const img = $('img');
  img.onload = () => { notesImg = img; draw(r) };
  img.src = '/api/image/' + r.id; $('pos').hidden = false;
  if (img.complete && img.naturalWidth) img.onload();
}

function draw(r) {
  const roiOf = Object.fromEntries(r.rois.map(x => [x.key, x]));
  // epic table
  const tb = $('grid').tBodies[0]; tb.innerHTML = '';
  for (const s of r.slots) {
    const iss = r.issues[s.letter] || [], lc = r.low_conf.includes(s.letter), ver = (r.verified || {})[s.letter];
    const lvl = iss.some(i => i.level == 'error') ? 'error' : (iss.length || lc ? 'warn' : (ver ? 'ok' : ''));
    const msgs = (ver ? [`<span class="tick" title="${ver}">✓</span> ${ver}`] : []).concat(iss.map(i => i.msg), lc ? ['low OCR confidence'] : []);
    const tr = document.createElement('tr'); tr.className = lvl; tr.dataset.r = s.key;
    tr.innerHTML = `<td class="l">${s.letter}</td><td>${s.label}</td><td><input class="v" data-k="${s.key}" value="${r.values[s.key] ?? ''}"></td><td class="cr"></td><td class="msg">${msgs.join('; ')}</td>`;
    tr.querySelector('.cr').appendChild(cropEl(roiOf[s.key]));
    tr.onmouseenter = () => hot(s.key, true); tr.onmouseleave = () => hot(s.key, false);
    tb.appendChild(tr);
  }
  // other findings
  const tx = $('gridx').tBodies[0]; tx.innerHTML = '';
  for (const x of r.rois.filter(q => q.group === 'other')) {
    const tr = document.createElement('tr'); tr.dataset.r = x.key;
    tr.innerHTML = `<td>${x.label}</td><td><input class="t nv" data-k="${x.key}" value="${r.other[x.key] ?? ''}"></td><td class="cr"></td><td class="msg">${x.found ? 'suggestion: check the crop' : 'label not found'}</td>`;
    tr.querySelector('.cr').appendChild(cropEl(x));
    tr.onmouseenter = () => hot(x.key, true); tr.onmouseleave = () => hot(x.key, false);
    tx.appendChild(tr);
  }
  // anatomy checklist
  const ta = $('gridan').tBodies[0]; ta.innerHTML = '';
  for (const x of r.rois.filter(q => q.group === 'anatomy')) {
    const tr = document.createElement('tr'); tr.dataset.r = x.key;
    const mm = x.kind === 'number';
    tr.innerHTML = `<td>${x.label}</td><td>${mm ? `<input class="t nv" style="width:70px" data-k="${x.key}" value="${r.anatomy[x.key] ?? ''}"> mm` :
      `<select class="nv" data-k="${x.key}"><option value="">(not entered)</option><option>Seen</option><option>Not seen</option></select>`}</td><td class="cr"></td>`;
    tr.querySelector('.cr').appendChild(cropEl(x, 22));
    tr.onmouseenter = () => hot(x.key, true); tr.onmouseleave = () => hot(x.key, false);
    ta.appendChild(tr);
  }
  // boxes over the photo: Epic and other regions (anatomy boxes would crowd the page)
  const bx = $('boxes'); bx.innerHTML = '';
  for (const x of r.rois.filter(q => q.box && q.group !== 'anatomy')) {
    const d = document.createElement('div'); d.className = 'rb'; d.dataset.r = x.key; d.title = x.label || x.key;
    d.style.cssText = `left:${x.box[0] * 100}%;top:${x.box[1] * 100}%;width:${x.box[2] * 100}%;height:${x.box[3] * 100}%`;
    d.onclick = () => { const i = document.querySelector(`tr[data-r="${x.key}"] input`); if (i) { i.scrollIntoView({ block: 'center' }); i.focus() } };
    d.onmouseenter = () => hot(x.key, true); d.onmouseleave = () => hot(x.key, false);
    bx.appendChild(d);
  }
  $('ok').disabled = false; $('plan').hidden = true;
  const n = Object.keys(r.issues).length, nv = Object.keys(r.verified || {}).length;
  $('summary').textContent = `${r.labels_found} of ${r.labels_total} printed labels found. ` + (nv ? `${nv} field(s) ✓ confirmed by formula. ` : '') +
    `${n} of ${r.slots.length} Epic field(s) need your attention (highlighted). Check every value against your handwriting. ` +
    ({ template: 'Printed form removed using the blank worksheet.', estimated: 'Printed form removed by estimate (no blank worksheet on file).', off: '' }[r.form_removal] || '');
}

const fileIn = $('file'), drop = $('drop');
fileIn.onchange = () => { sendFile(fileIn.files[0]); fileIn.value = '' };
drop.ondragover = e => { e.preventDefault(); drop.classList.add('over') };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); sendFile(e.dataTransfer.files[0]) };
window.addEventListener('paste', e => { const f = [...(e.clipboardData?.files || [])][0]; if (f) sendFile(f) });
