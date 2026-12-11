const $ = (selector) => document.querySelector(selector);
const question = $('#question');
const sql = $('#sql');
const run = $('#run');
const generate = $('#generate');
const results = $('#results');
const rowCount = $('#row-count');
const message = $('#message');
let currentSql = null;
const schemaField = document.createElement('div');
schemaField.className = 'model-field';
schemaField.innerHTML = '<label for="schema-mode">SCHEMA CONTEXT</label><select id="schema-mode"><option value="retrieval">Keyword retrieval</option><option value="hybrid">Hybrid (keywords + embeddings)</option><option value="full">Full schema</option></select>';
$('.model-field').after(schemaField);
const schemaMode = $('#schema-mode');
const generationField = document.createElement('div');
generationField.className = 'model-field';
generationField.innerHTML = '<label for="generation-mode">GENERATION</label><select id="generation-mode"><option value="direct">Direct</option><option value="structured">Extract requirements</option></select>';
schemaField.after(generationField);
const generationMode = $('#generation-mode');
fetch('/api/config').then(response => response.json()).then(config => {
  $('.database-pill strong').textContent = config.schema;
  if (config.schema !== 'sales') {
    document.querySelectorAll('.example').forEach((button, index) => {
      const table = config.tables[index % config.tables.length];
      button.textContent = `List the ${table.replaceAll('_', ' ')}.`;
    });
  }
}).catch(() => {});

const KEYWORDS = /^(select|from|where|join|left|right|inner|outer|full|on|and|or|not|group|by|order|having|limit|offset|as|distinct|case|when|then|else|end|in|is|null|between|like|ilike|asc|desc|count|sum|avg|min|max|coalesce|date_trunc|lower|upper|exists|interval)$/i;
function highlight(text) {
  sql.replaceChildren(); sql.classList.remove('empty');
  for (const token of text.match(/'(?:[^']|'')*'|\d+(?:\.\d+)?|\w+|\s+|./g) || []) {
    const kind = token.startsWith("'") ? 'string' : /^\d/.test(token) ? 'number' : KEYWORDS.test(token) ? 'keyword' : null;
    if (!kind) { sql.append(token); continue; }
    const span = document.createElement('span'); span.className = `tok-${kind}`; span.textContent = token; sql.append(span);
  }
}
function chart(data) {
  // Bar chart for label/number results, the common shape of aggregate questions.
  const rows = data.rows.filter(row => row[1] !== null && row[1] !== '' && Number.isFinite(Number(row[1])));
  if (data.columns.length !== 2 || rows.length < 2 || rows.length !== data.rows.length || rows.length > 30) return;
  const max = Math.max(...rows.map(row => Math.abs(Number(row[1])))) || 1;
  const figure = document.createElement('figure'); figure.className = 'bar-chart';
  figure.setAttribute('aria-label', `${data.columns[1]} by ${data.columns[0]}`);
  rows.forEach(([label, value]) => {
    const line = document.createElement('div'); line.className = 'bar-row';
    const name = document.createElement('span'); name.textContent = label === null ? 'NULL' : String(label);
    const track = document.createElement('span'); track.className = 'bar-track';
    const bar = document.createElement('span'); bar.className = 'bar'; bar.style.width = `${Math.abs(Number(value)) / max * 100}%`;
    const amount = document.createElement('span'); amount.className = 'bar-value'; amount.textContent = Number(value).toLocaleString();
    track.append(bar); line.append(name, track, amount); figure.append(line);
  });
  results.append(figure);
}
function notice(text, isError = false) {
  message.textContent = text;
  message.className = `message${isError ? ' error' : ''}`;
  message.hidden = !text;
}
function clearResults() {
  results.className = 'results-empty';
  results.replaceChildren();
  const icon = document.createElement('div'); icon.className = 'result-icon'; icon.textContent = '▦';
  const title = document.createElement('strong'); title.textContent = 'Your results will show up here';
  const description = document.createElement('p'); description.textContent = 'Generate and run a query to see your data.';
  results.append(icon, title, description);
  rowCount.textContent = 'AWAITING QUERY';
}
async function post(path, payload) {
  const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed.');
  return data;
}
function invalidate() {
  currentSql = null; run.disabled = true;
  sql.textContent = 'Your generated SQL will appear here.'; sql.classList.add('empty');
  $('#notes').hidden = true; clearResults(); notice('');
}
question.addEventListener('input', invalidate);
$('#model').addEventListener('input', invalidate);
schemaMode.addEventListener('change', invalidate);
generationMode.addEventListener('change', invalidate);
document.querySelectorAll('.example').forEach(button => button.addEventListener('click', () => {
  question.value = button.childNodes[0].textContent.trim(); invalidate(); question.focus();
}));
$('#question-form').addEventListener('submit', async event => {
  event.preventDefault(); invalidate(); clearResults(); notice('');
  sql.textContent = 'Generating SQL…'; sql.classList.add('empty'); $('#notes').hidden = true;
  generate.disabled = true; generate.textContent = 'Generating…';
  const requestedQuestion = question.value, requestedModel = $('#model').value, requestedMode = schemaMode.value, requestedGeneration = generationMode.value;
  try {
    const data = await post('/api/generate', {question: requestedQuestion, model: requestedModel, schema_mode: requestedMode, generation_mode: requestedGeneration});
    if (question.value !== requestedQuestion || $('#model').value !== requestedModel || schemaMode.value !== requestedMode || generationMode.value !== requestedGeneration) {
      sql.textContent = 'Question changed. Generate a new query.'; return;
    }
    currentSql = data.clarification ? null : data.sql;
    if (data.sql) highlight(data.sql); else sql.textContent = 'No query generated.';
    sql.classList.toggle('empty', !data.sql);
    const notes = [data.schema_mode === 'full' ? 'Schema: full schema' : `Retrieved tables: ${(data.retrieved_tables || []).join(', ') || 'all available'}${data.retrieval_details?.fallback ? ' (full-schema fallback)' : ''}`, ...(data.requirements ? [`Extracted requirements:\n${JSON.stringify(data.requirements, null, 2)}`] : []), ...(data.repairs || []).map((repair, index) => `Self-correction ${index + 1}: ${repair.error}`), ...(data.tool_calls || []).map(call => `Tool ${call.name}: ${call.result}`), ...(data.assumptions || []).map(item => `Assumption: ${item}`), ...(data.clarification ? [`Clarification: ${data.clarification}`] : [])];
    $('#notes').textContent = notes.join('\n'); $('#notes').hidden = !notes.length;
    run.disabled = !currentSql;
    notice(data.clarification ? 'A clarification is needed before running.' : 'SQL generated. Review it before running.');
  } catch (error) { sql.textContent = 'Your generated SQL will appear here.'; notice(error.message, true); }
  finally { generate.disabled = false; generate.innerHTML = 'Generate SQL <span>→</span>'; }
});
run.addEventListener('click', async () => {
  if (!currentSql) return;
  const submittedSql = currentSql; run.disabled = true; notice('Running query…');
  try {
    const data = await post('/api/run', {sql: submittedSql});
    if (currentSql !== submittedSql) return;
    results.replaceChildren(); results.className = 'table-wrap';
    const table = document.createElement('table'), head = document.createElement('thead'), header = document.createElement('tr');
    data.columns.forEach(column => { const cell = document.createElement('th'); cell.textContent = column; header.append(cell); });
    head.append(header); table.append(head);
    const body = document.createElement('tbody');
    data.rows.forEach(row => { const tr = document.createElement('tr'); row.forEach(value => { const td = document.createElement('td'); td.textContent = value === null ? 'NULL' : String(value); tr.append(td); }); body.append(tr); });
    table.append(body); chart(data); results.append(table);
    if (!data.rows.length) { const empty = document.createElement('p'); empty.className = 'no-rows'; empty.textContent = 'No rows returned.'; results.append(empty); }
    rowCount.textContent = `${data.rows.length} ${data.rows.length === 1 ? 'ROW' : 'ROWS'}${data.truncated ? ' · TRUNCATED' : ''}`;
    notice(data.truncated ? 'Showing the first 100 rows.' : 'Query complete.');
  } catch (error) { if (currentSql === submittedSql) notice(error.message, true); }
  finally { run.disabled = !currentSql; }
});
