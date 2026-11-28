const $ = (id) => document.getElementById(id);
const message = (value) => { $('message').textContent = value; };
async function post(path, body = {}) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Paper-Request': '1' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed');
  return data;
}
async function refresh() {
  const data = await (await fetch('/api/status')).json();
  $('network').textContent = `${data.network} · local workspace`;
  $('funding-address').textContent = data.funding_address || 'No funding address yet';
  $('create-funding').textContent = data.funding_address ? 'Funding wallet ready' : 'Create funding wallet';
  $('create-funding').disabled = Boolean(data.funding_address);
  $('fund').disabled = !data.indexer_configured;
  $('funding-hint').textContent = data.indexer_configured
    ? 'Funding broadcasts a transaction. Check the address and total before you continue. The PDF contains private spending keys.'
    : 'Funding needs this operator’s CATECASH_INDEXER setting. Unfunded PDF generation is ready now.';
}
$('create-funding').onclick = async () => {
  $('create-funding').disabled = true;
  message('Creating a local wallet...');
  try { await post('/api/funding-wallet'); await refresh(); message('Funding address ready. Send CATE to this address and wait for confirmation before funding a batch.'); }
  catch (error) { message(error.message); $('create-funding').disabled = false; }
};
$('generate').onclick = async () => {
  const count = Number($('count').value);
  const amount = $('amount').value.trim();
  const fund = $('fund').checked;
  if (fund && !confirm(`Broadcast funding for ${count} wallets at ${amount} CATE each (${count * Number(amount)} CATE total, plus fees)?`)) return;
  $('generate').disabled = true;
  message(fund ? 'Generating wallets and broadcasting funding...' : 'Generating wallets and PDF...');
  try {
    const data = await post('/api/generate', { count, amount, fund });
    const section = $('result');
    section.replaceChildren();
    const title = document.createElement('h2'); title.textContent = `Batch ${data.id}`;
    const status = document.createElement('p'); status.textContent = `${data.count} wallet(s) · ${data.network} · ${data.funding}`;
    const link = document.createElement('a'); link.href = data.download; link.textContent = 'Download private PDF';
    const list = document.createElement('ul');
    for (const address of data.addresses) { const item = document.createElement('li'); item.textContent = address; list.append(item); }
    section.append(title, status, link, list); section.hidden = false;
    message('PDF saved locally. Keep it private and print on a trusted printer.');
  } catch (error) { message(error.message); }
  finally { $('generate').disabled = false; }
};
refresh().catch(error => message(error.message));
