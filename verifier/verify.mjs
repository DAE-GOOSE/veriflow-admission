// Independent vf/0.1 and vf/0.2 transition replay and vf/signed-bundle/1 signature verification.
// Only built-in Node modules. No gateway, Python or npm dependencies.
import { createHash, createPublicKey, verify } from 'node:crypto';
import { readFileSync } from 'node:fs';

function check(ok, message = 'invalid data') {
  if (!ok) throw new Error(message);
}
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const keys = obj => Object.keys(obj).sort();
const named = k => typeof k === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(k);
const length = x => [...x].length;
const sha = text => createHash('sha256').update(text, 'utf8').digest('hex');
const hash = v => sha(canon(v));
const equal = (a,b) => canon(a) === canon(b);

function shape(v, expected) {
  check(object(v) && equal(keys(v), [...expected].sort()), 'unexpected fields');
}

function canon(x, depth = 0) {
  check(depth <= 32, 'too deep');
  const encode = v => canon(v, depth+1);
  if (Array.isArray(x)) return '['+x.map(encode).join(',')+']';
  if (object(x)) {
    const entries = keys(x).map(k => {
      check(!/[^\x00-\x7f]/.test(k), 'non-ASCII key');
      return JSON.stringify(k)+':'+encode(x[k]);
    });
    return '{'+entries.join(',')+'}';
  }
  check(Number.isSafeInteger(x) || (typeof x === 'string' && !/[\ud800-\udfff]/u.test(x)),
        'unsupported JSON value');
  return JSON.stringify(x);
}

function compile(p) {
  const required = ['action','fields','derived','rules'];
  if (object(p) && Object.hasOwn(p,'intent')) {
    check(p.intent === 'required', 'invalid intent mode');
    required.push('intent');
  }
  shape(p,required);
  check(named(p.action) && object(p.fields) && keys(p.fields).length &&
        object(p.derived) && Array.isArray(p.rules), 'bad policy');
  const kinds = new Map(Object.entries(p.fields));
  for (const [k,t] of kinds) check(named(k) && ['text','int'].includes(t));
  const order = [], pending = new Set(keys(p.derived));
  while (pending.size) {
    const size = pending.size;
    for (const k of pending) {
      shape(p.derived[k], ['from','op']);
      const {from,op} = p.derived[k];
      check(named(k) && !kinds.has(k) && named(from) && ['length','sha256'].includes(op));
      if (!kinds.has(from)) continue;
      check(kinds.get(from) === 'text');
      kinds.set(k, op === 'length' ? 'int' : 'text');
      order.push({k,from,op});
      pending.delete(k);
    }
    check(size !== pending.size, 'invalid dependencies');
  }
  const ids = new Set();
  for (const r of p.rules) {
    shape(r,['id','field','op','value','severity']);
    check(named(r.id) && !ids.has(r.id) && kinds.get(r.field) === 'int' &&
          Number.isSafeInteger(r.value) && ['min','max'].includes(r.op) &&
          ['error','warn'].includes(r.severity), 'invalid rule');
    ids.add(r.id);
  }
  return order;
}

function apply(p,order,previous,patch) {
  const state = {...previous,...patch};
  const dirty = new Set();
  for (const k of keys(patch)) {
    check(Object.hasOwn(p.fields,k), 'forbidden patch');
    if (patch[k] !== previous[k]) dirty.add(k);
  }
  check(dirty.size, 'no change');
  for (const [k,t] of Object.entries(p.fields)) {
    check(t === 'int' ? Number.isSafeInteger(state[k]) : typeof state[k] === 'string', 'field type');
  }
  const recomputed = [], warnings = [];
  for (const {k,from,op} of order) {
    // Recompute even unaffected fields. Track the protocol's incremental trace separately.
    state[k] = op === 'length' ? length(state[from]) : sha(state[from]);
    if (dirty.has(from)) {
      dirty.add(k);
      recomputed.push(k);
    }
  }
  for (const {field,op,value,id,severity} of p.rules) {
    if (op === 'min' ? state[field] < value : state[field] > value) {
      check(severity === 'warn','hard rule failed');
      warnings.push(id);
    }
  }
  return {state,warnings,recomputed};
}

function enforce(p,previous,next,contract) {
  check(object(contract) && keys(contract).length > 0,'intent contract required');
  const changed = keys(p.fields).filter(k => previous[k] !== next[k]);
  check(equal(changed,keys(contract)),'changed fields differ from contract');
  for (const k of changed) {
    shape(contract[k],['op','value']);
    const {op,value} = contract[k];
    const old = previous[k], actual = next[k];
    const appropriate = v => typeof v === typeof old;
    let ok = false;
    switch (op) {
      case 'set':
        ok = actual === value;
        break;
      case 'copy':
        ok = named(value) && Object.hasOwn(p.fields,value) && actual === previous[value];
        break;
      case 'add':
        ok = Number.isSafeInteger(old) && Number.isSafeInteger(value) &&
             BigInt(actual) === BigInt(old) + BigInt(value);
        break;
      case 'append':
        ok = typeof old === 'string' && typeof value === 'string' && actual === old + value;
        break;
      case 'one_of':
        ok = Array.isArray(value) && value.every(appropriate) &&
             new Set(value).size === value.length && value.includes(actual);
        break;
    }
    check(ok,'intent mismatch: '+k);
  }
}

function replay(bundle,expected) {
  shape(bundle,['policy','initial','history','head']);
  const {policy:p,initial,history,head} = bundle;
  const order = compile(p), policy = hash(p);
  shape(initial,keys(p.fields));
  check(Array.isArray(history));
  const {state} = apply(p,order,Object.create(null),initial);
  let before = {state,version:0,head:hash([policy,state])};
  const seen = new Set();
  for (const receipt of history) {
    const {intent,request_id} = receipt;
    shape(intent,['action','patch']);
    check(intent.action === p.action && object(intent.patch), 'invalid intent');
    check(typeof request_id === 'string' && length(request_id)>0 && length(request_id)<=128 &&
          !seen.has(request_id), 'invalid request ID');
    seen.add(request_id);
    const change = apply(p,order,before.state,intent.patch);
    const version = before.version + 1;
    const body = {protocol:'vf/0.1',policy,request_id,before,intent,version,...change};
    if (p.intent === 'required') {
      enforce(p,before.state,change.state,receipt.contract);
      body.protocol = 'vf/0.2';
      body.contract = receipt.contract;
    }
    const next = hash(body);
    check(equal(receipt,{...body,head:next}), 'receipt mismatch at version '+version);
    before = {state:change.state,version,head:next};
  }
  check(head === before.head && (expected === undefined || expected === head),'wrong final head');
  return {verified:before.version,head,policy};
}

try {
  const [file,pem,expected] = process.argv.slice(2);
  check(file && pem && process.argv.length<=5, 'usage: node verify.mjs signed.json public.pem [trusted-head]');
  const raw = readFileSync(file);
  const envelope = JSON.parse(raw.toString('utf8'));
  shape(envelope,['format','bundle','signature']);
  const {format,bundle,signature} = envelope;
  check(format === 'vf/signed-bundle/1' && raw.equals(Buffer.from(canon(envelope))),
        'noncanonical envelope');
  check(typeof signature==='string' && /^[0-9a-f]{128}$/.test(signature), 'signature encoding');
  const key = createPublicKey(readFileSync(pem));
  check(key.asymmetricKeyType === 'ed25519' &&
        verify(null,Buffer.from(canon([format,bundle])),key,Buffer.from(signature,'hex')),
        'signature mismatch');
  console.log(canon(replay(bundle,expected)));
} catch (err) {
  console.error('FAILED', err.message);
  process.exitCode = 1;
}
