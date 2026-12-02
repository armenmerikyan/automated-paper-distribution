const $ = id => document.getElementById(id);
let status = null;
let requestStarted = 0;
let requestInFlight = false;
let currentBatchFunding = null;
let balanceNetwork = null;
const walletBalances = new Map();
const balanceChecksInFlight = new Set();
const message = value => { $('message').textContent = value; };

async function post(path, body = {}) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Paper-Request': '1' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed');
  return data;
}

function settings() {
  const style = $('style').value;
  const layout = style === 'banknote' ? 6 : Number($('layout').value);
  const pages = Number($('pages').value);
  return { network: $('network-select').value, denomination: $('denomination').value,
    style, layout, pages, count: pages * layout,
    note: $('note').value.trim(), fund: false };
}

function update() {
  const s = settings();
  $('layout-field').hidden = s.style === 'banknote';
  $('banknote-info').hidden = s.style !== 'banknote';
  const max = Math.floor((status?.max_wallets || 50) / s.layout);
  $('pages').max = String(max);
  const limit = s.style === 'banknote' ? 48 : { 1: 150, 4: 80, 16: 32 }[s.layout];
  $('note').maxLength = limit;
  $('note-limit').textContent = `${s.note.length} / ${limit} characters`;
  const pdfPages = s.pages;
  $('batch-summary').textContent = `${s.pages} sheet(s) · ${s.count} wallet(s) · ${pdfPages} PDF page(s) · maximum ${max} sheets`;
  const info = status?.networks?.[s.network];
  $('network').textContent = `${s.network} · local workspace`;
  $('funding-address').textContent = info?.funding_address || 'No funding address yet for this network';
  $('create-funding').textContent = info?.funding_address ? 'Funding wallet ready' : 'Create funding wallet';
  $('create-funding').disabled = Boolean(info?.funding_address);
  $('check-balance').disabled = !info?.funding_address;
  if (balanceNetwork !== s.network) {
    balanceNetwork = s.network;
    $('balance').textContent = info?.funding_address
      ? 'Check the public funding address and saved wallet balance. This does not sync the wallet.'
      : 'Create this network’s funding wallet to check its balance.';
  }
}

async function refresh() {
  status = await (await fetch('/api/status')).json();
  update();
}

function showBatch(data, previous = false) {
  currentBatchFunding = data.funding;
  $('saved-batches').value = data.id;
  if ($('network-select').value !== data.network) {
    $('network-select').value = data.network;
    update();
  }
  const section = $('result');
  section.replaceChildren();
  const title = document.createElement('h2'); title.textContent = `${previous ? 'Previous batch' : 'Batch'} ${data.id}`;
  const summary = document.createElement('p');
  summary.textContent = `${data.pages} sheet(s) · ${data.count} wallet(s) · ${data.network} · funding ${data.funding}${data.amount ? ` · ${data.amount} CATE per wallet` : ''}`;
  const actions = document.createElement('div');
  actions.className = 'result-actions';
  const view = document.createElement('a');
  view.href = data.view;
  view.target = '_blank';
  view.rel = 'noopener';
  view.textContent = 'View PDF';
  const link = document.createElement('a'); link.href = data.download; link.textContent = 'Download private PDF';
  actions.append(view, link);
  const privateNote = document.createElement('p');
  privateNote.className = 'fine';
  privateNote.textContent = 'The PDF contains every private spending key. View it only on this trusted computer.';
  const funding = document.createElement('div');
  funding.className = 'batch-funding';
  if (data.funding === 'unfunded') {
    const amountLabel = document.createElement('label');
    amountLabel.textContent = 'CATE per wallet';
    const amountInput = document.createElement('input');
    amountInput.type = 'text';
    amountInput.inputMode = 'decimal';
    amountInput.value = '1';
    amountInput.placeholder = '1';
    amountLabel.append(amountInput);
    const fundButton = document.createElement('button');
    fundButton.type = 'button';
    fundButton.textContent = 'Fund this batch';
    const info = status?.networks?.[data.network];
    fundButton.disabled = !info?.indexer_configured || !info?.funding_address;
    const fundingHint = document.createElement('p');
    fundingHint.className = 'fine';
    fundingHint.textContent = !info?.indexer_configured
      ? `Configure the ${data.network} indexer before funding this saved batch.`
      : !info?.funding_address
        ? `Create and fund the ${data.network} funding wallet before funding this saved batch.`
        : 'Funding sends to the addresses already in this PDF. Transparent deposits may need shielding and confirmation first.';
    fundButton.onclick = async () => {
      const amount = amountInput.value.trim();
      if (!/^\d+(?:\.\d{1,8})?$/.test(amount) || Number(amount) <= 0) {
        message('Enter a positive CATE amount with up to 8 decimals.'); return;
      }
      const units = BigInt(amount.split('.')[0]) * 100000000n + BigInt((amount.split('.')[1] || '').padEnd(8, '0'));
      const total = units * BigInt(data.count);
      const whole = total / 100000000n;
      const fraction = String(total % 100000000n).padStart(8, '0').replace(/0+$/, '');
      const formatted = `${whole}${fraction ? '.' + fraction : ''}`;
      if (!confirm(`Fund saved batch ${data.id}?\n${data.count} existing ${data.network} addresses · ${amount} CATE each · ${formatted} CATE plus fees total.\nTransparent funds may be shielded first; wait for confirmation before sending.`)) return;
      fundButton.disabled = true;
      requestInFlight = true;
      currentBatchFunding = 'pending';
      message('Checking the funding wallet. Transparent deposits will be shielded first if needed.');
      try {
        const funded = await post(`/api/batches/${data.id}/fund`, { amount });
        showBatch(funded);
        await loadSavedBatches();
      } catch (error) {
        try {
          const response = await fetch(`/api/batches/${data.id}/status`);
          if (response.ok) showBatch(await response.json());
          await loadSavedBatches();
        } catch {}
        message(error.message);
      } finally {
        requestInFlight = false;
        $('generate').disabled = currentBatchFunding === 'pending';
      }
    };
    funding.append(amountLabel, fundButton, fundingHint);
  }
  const check = document.createElement('button');
  check.type = 'button';
  check.textContent = walletBalances.has(data.id) ? 'Check wallet balances again' : 'Check wallet balances';
  check.disabled = balanceChecksInFlight.has(data.id);
  const balanceStatus = document.createElement('p');
  balanceStatus.className = 'fine';
  const balances = walletBalances.get(data.id);
  balanceStatus.textContent = check.disabled ? 'Checking on-chain balances for these addresses...'
    : balances ? `${balances.available} of ${data.count} address balances checked. Confirmed on-chain amounts; unavailable lookups are shown separately.`
      : 'Balances have not been checked. This reads public addresses only and does not create wallets or send funds.';
  const list = document.createElement('ul');
  const byAddress = new Map((balances?.wallets || []).map(item => [item.address, item.balance_cate]));
  for (const address of data.addresses) {
    const item = document.createElement('li');
    const amount = document.createElement('span');
    amount.className = 'wallet-balance';
    amount.textContent = byAddress.has(address)
      ? byAddress.get(address) === null ? ' · balance unavailable' : ` · ${byAddress.get(address)} CATE confirmed`
      : ' · balance not checked';
    item.append(document.createTextNode(address), amount);
    list.append(item);
  }
  check.onclick = async () => {
    balanceChecksInFlight.add(data.id);
    check.disabled = true;
    balanceStatus.textContent = 'Checking on-chain balances for these addresses...';
    try {
      const response = await fetch(`/api/batches/${data.id}/balances`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Balance check failed');
      walletBalances.set(data.id, result);
      balanceChecksInFlight.delete(data.id);
      showBatch(data);
    } catch (error) {
      balanceChecksInFlight.delete(data.id);
      check.disabled = false;
      balanceStatus.textContent = error.message;
    }
  };
  section.append(title, summary, actions, privateNote, funding, check, balanceStatus, list); section.hidden = false;
  $('generate').disabled = data.funding === 'pending' || requestInFlight;
  if (data.funding === 'pending') message('PDF saved. Funding is in progress. Do not start another batch.');
  else if (data.funding === 'unknown') message('Funding result is uncertain. Check wallet history and these addresses before any retry. Keep the PDF.');
  else if (data.funding === 'not_sent') message(data.funding_note || 'Funding was not sent. The PDF is saved. Check the funding wallet before sending.');
  else if (data.funding === 'broadcast') message(previous
    ? 'Previous batch shown. Configure a new batch and click Generate batch for new addresses.'
    : 'Funding transaction broadcast. Check confirmations before distributing the printouts.');
  else message('PDF saved locally. Keep it private and print on a trusted printer.');
}

async function pollLatest() {
  const response = await fetch('/api/latest-batch');
  if (!response.ok) return;
  const { batch } = await response.json();
  if (!batch) return;
  if (requestStarted && batch.created_at < requestStarted - 2) return;
  showBatch(batch, !requestStarted);
}

async function loadSavedBatches() {
  const response = await fetch('/api/batches');
  if (!response.ok) return;
  const { batches } = await response.json();
  const select = $('saved-batches');
  const selected = select.value;
  select.replaceChildren(...batches.map(batch => {
    const option = document.createElement('option');
    option.value = batch.id;
    option.textContent = `${batch.id.slice(0, 8)} · ${batch.network} · ${batch.count} wallets · ${batch.funding}`;
    return option;
  }));
  $('saved-picker').hidden = batches.length === 0;
  if (batches.some(batch => batch.id === selected)) select.value = selected;
}

$('saved-batches').onchange = async () => {
  const response = await fetch(`/api/batches/${$('saved-batches').value}/status`);
  const data = await response.json();
  if (!response.ok) return message(data.error || 'Could not load saved batch');
  showBatch(data, true);
};

$('create-funding').onclick = async () => {
  const network = $('network-select').value;
  $('create-funding').disabled = true;
  message(`Creating a local ${network} funding wallet...`);
  try {
    await post('/api/funding-wallet', { network });
    await refresh();
    await pollLatest();
    message('Funding address ready. Send CATE to this address and wait for confirmation before funding a batch.');
  } catch (error) {
    message(error.message);
    $('create-funding').disabled = false;
  }
};

$('check-balance').onclick = async () => {
  const network = $('network-select').value;
  $('check-balance').disabled = true;
  $('balance').textContent = 'Checking the funding address and saved wallet...';
  try {
    const response = await fetch(`/api/funding-balance?network=${encodeURIComponent(network)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Balance check failed');
    if ($('network-select').value === network) {
      const onChain = data.on_chain_address_cate === null
        ? 'On-chain address balance unavailable.'
        : `On-chain funding address: ${data.on_chain_address_cate} CATE.`;
      $('balance').textContent = `${onChain} Saved wallet: ${data.shielded_cate} CATE shielded for sending, ${data.transparent_cate} CATE in transparent deposits, ${data.unconfirmed_cate} CATE unconfirmed. Checking does not sync the wallet.`;
    }
  } catch (error) {
    if ($('network-select').value === network) $('balance').textContent = error.message;
  } finally {
    $('check-balance').disabled = !status?.networks?.[$('network-select').value]?.funding_address;
  }
};

$('generate').onclick = async () => {
  const s = settings();
  if (!Number.isInteger(s.pages) || s.pages < 1 || s.count > (status?.max_wallets || 50)) {
    message(`Choose 1 to ${Math.floor((status?.max_wallets || 50) / s.layout)} sheets for this layout.`);
    return;
  }
  const noteLimit = s.style === 'banknote' ? 48 : { 1: 150, 4: 80, 16: 32 }[s.layout];
  if (s.note.length > noteLimit || (s.style === 'banknote' && s.note.split(/\r?\n/).length > 3)) {
    message(`Shorten the note to ${noteLimit} characters and at most three lines for banknotes.`);
    return;
  }
  $('generate').disabled = true;
  $('result').hidden = true;
  requestInFlight = true;
  requestStarted = Date.now() / 1000;
  message('Generating wallets and an unfunded PDF...');
  try {
    const data = await post('/api/generate', s);
    requestInFlight = false;
    await loadSavedBatches();
    showBatch(data);
  } catch (error) {
    requestInFlight = false;
    await pollLatest().catch(() => {});
    message(`${$('result').hidden ? 'No new wallets were generated. ' : ''}${error.message}`);
  } finally {
    if ($('result').hidden) $('generate').disabled = false;
  }
};

for (const id of ['network-select', 'style', 'layout', 'pages', 'note']) {
  $(id).addEventListener(id === 'pages' || id === 'note' ? 'input' : 'change', update);
}
refresh().then(async () => { await loadSavedBatches(); await pollLatest(); }).catch(error => message(error.message));
setInterval(() => { if (requestInFlight || currentBatchFunding === 'pending') pollLatest().catch(() => {}); }, 5000);
