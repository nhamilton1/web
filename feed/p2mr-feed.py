#!/usr/bin/env python3
"""Writes the recent P2MR (segwit v2) transactions of the signet to a JSON file.

Polls the local bitcoind every POLL seconds: new blocks (getblock verbosity 3, which
carries prevouts) and the mempool. A transaction is listed if it creates a P2MR output
or spends one; each spend is classified by its leaf version (0xc2 PQC, 0xc4 ECC).
"""
import base64, json, os, sys, time, urllib.request

RPC_URL = os.environ.get('RPC_URL', 'http://127.0.0.1:38332/')
RPC_USER = os.environ.get('RPC_USER', 'explorer')
OUT = os.environ.get('OUT', '/run/p2mr-feed/p2mr-recent.json')
POLL = int(os.environ.get('POLL', '10'))
KEEP = int(os.environ.get('KEEP', '25'))        # confirmed txs kept in the list
MAX_SCAN = int(os.environ.get('MAX_SCAN', '2000'))  # deepest first scan
P2MR = 'witness_v2_p2mr'

pw = open(os.path.join(os.environ['CREDENTIALS_DIRECTORY'], 'rpcpass')).read().strip()
AUTH = 'Basic ' + base64.b64encode(f'{RPC_USER}:{pw}'.encode()).decode()


def rpc(method, *params):
    req = urllib.request.Request(RPC_URL, json.dumps({'id': 0, 'method': method, 'params': list(params)}).encode(),
                                 {'Authorization': AUTH, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.load(r)
    if res.get('error'):
        raise RuntimeError(f"{method}: {res['error']}")
    return res['result']


def leaf_kind(witness):
    w = list(witness or [])
    if len(w) >= 2 and w[-1].startswith('50'):   # annex
        w.pop()
    if not w:
        return 'unknown'
    lv = int(w[-1][:2], 16) & 0xfe
    return {0xc2: 'pqc', 0xc4: 'ecc'}.get(lv, f'0x{lv:02x}')


def classify(tx):
    outs = [o for o in tx['vout'] if o['scriptPubKey'].get('type') == P2MR]
    spends = [leaf_kind(i.get('txinwitness')) for i in tx['vin']
              if i.get('prevout', {}).get('scriptPubKey', {}).get('type') == P2MR]
    if not outs and not spends:
        return None
    fee = tx.get('fee')
    return {
        'txid': tx['txid'],
        'outputs': len(outs),
        'value': sum(round(o['value'] * 1e8) for o in outs),
        'spends': spends,
        'vsize': tx['vsize'],
        'fee': round(fee * 1e8) if fee is not None else None,
    }


hashes = {}       # height -> block hash already scanned
confirmed = {}    # height -> [entry, ...] in block order
mempool = {}      # txid -> entry or None (not P2MR)


def scan_blocks():
    tip = rpc('getblockcount')
    floor = max(0, tip - MAX_SCAN + 1)
    todo, h = [], tip
    while h >= floor and hashes.get(h) != (bh := rpc('getblockhash', h)):
        todo.append((h, bh))
        h -= 1
    for h in [h for h in hashes if h > tip]:      # chain got shorter
        hashes.pop(h); confirmed.pop(h, None)
    for h, bh in reversed(todo):
        b = rpc('getblock', bh, 3)
        found = []
        for tx in b['tx']:
            e = classify(tx)
            if e:
                e.update(height=h, time=b['time'])
                found.append(e)
        hashes[h] = bh
        if found:
            confirmed[h] = found
        else:
            confirmed.pop(h, None)
    # keep only the blocks holding the newest KEEP txs (and the hash cache bounded)
    n = 0
    for h in sorted(confirmed, reverse=True):
        if n >= KEEP:
            confirmed.pop(h)
        else:
            n += len(confirmed[h])
    for h in [h for h in hashes if h < tip - MAX_SCAN]:
        hashes.pop(h)
    return tip


def scan_mempool():
    now = int(time.time())
    txids = set(rpc('getrawmempool'))
    for t in list(mempool):
        if t not in txids:
            mempool.pop(t)
    for t in txids - mempool.keys():
        try:
            # mempool txs come without prevouts and fee: fill them in (the node has txindex)
            tx = rpc('getrawtransaction', t, 1)
            for i in tx['vin']:
                if 'txid' in i:
                    i['prevout'] = rpc('getrawtransaction', i['txid'], 1)['vout'][i['vout']]
            tx['fee'] = rpc('getmempoolentry', t)['fees']['base']
            e = classify(tx)
        except RuntimeError:
            continue   # left the mempool meanwhile
        if e:
            e.update(height=None, time=now)
        mempool[t] = e


def write(tip):
    pending = sorted((e for e in mempool.values() if e), key=lambda e: -e['time'])
    done = [e for h in sorted(confirmed, reverse=True) for e in reversed(confirmed[h])][:KEEP]
    data = {'updated': int(time.time()), 'tip': tip, 'txs': pending + done}
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(data, f, separators=(',', ':'))
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)


while True:
    try:
        tip = scan_blocks()
        scan_mempool()
        write(tip)
    except Exception as e:   # node restarting, timeout: try again next round
        print(f'p2mr-feed: {e}', file=sys.stderr, flush=True)
    time.sleep(POLL)
