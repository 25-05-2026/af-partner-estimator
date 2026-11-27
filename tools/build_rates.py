"""Build the rate card from extracted lender rows.

Input:  a folder of group_*.json files (rows in the extraction schema, see SETUP.md).
Output: private/rates-master.csv  every row with lender, product, source, notes and status (NOT published)
        rates.json                public feed: active rows only, criteria + rate, no lender details

Usage: python -I tools/build_rates.py private/sources
"""
import csv, glob, json, os, re, sys, datetime

SRC = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODES = {'RACV': 'RV', 'Latitude': 'LT', 'Westpac': 'WP', 'Angle': 'AN', 'Metro Consumer': 'MC', 'Metro': 'MT',
         'Pepper': 'PP', 'Resimac': 'RS', 'Branded': 'BF', 'Plenti': 'PL'}

PUBLIC = ['id', 'loan_type', 'condition', 'vehicle_age_min', 'vehicle_age_max', 'age_at_end_max',
          'credit_score_min', 'credit_score_max', 'residential', 'employment', 'job_months_min',
          'asset_backed', 'gst_registered', 'comparable_credit', 'abn_months_min', 'min_deposit_pct',
          'min_loan', 'max_loan', 'min_term_months', 'max_term_months', 'max_residual_pct', 'doc_type', 'fuel', 'brokerage_pct', 'partner_note', 'gst_months_min', 'structure', 'rate']
MASTER = ['id', 'active', 'status_note', 'lender', 'product'] + PUBLIC[1:] + ['rate_basis', 'source', 'notes']

# Lenders that price on their own risk grade with no credit score mapping: the cheapest grade would
# otherwise match every client. Off until Michael decides how to map them.
RISK_GRADED = {'LT': 'Card row replaced by the estimated credit score mapping rows below',
               'AN': 'Card row replaced by the estimated credit score mapping rows below',
}


def status(code, r):
    text = (r['product'] + ' ' + r['notes']).lower()
    if code in RISK_GRADED:
        return RISK_GRADED[code]
    if code == 'PP' and 'Tier A' not in r['product']:
        return 'Pepper commercial is for asset backed clients only (Michael, 2026-11-12)'
    if code == 'PP' and 'private sale' in r['product'].lower():
        return 'Private sale pricing (partners quote dealer sales)'
    if code == 'WP' and 'private sale' in (r['product'] + r['notes']).lower():
        return 'Private sale pricing (partners quote dealer sales)'
    if 'spring promo' in r['product'].lower():
        return 'Promo stacked on the 2% broker discount; card does not confirm they combine'
    return ''


rows = []
for path in sorted(glob.glob(os.path.join(SRC, 'group_*.json'))):
    rows += json.load(open(path, encoding='utf-8'))

counters, out = {}, []
for r in rows:
    code = next(c for k, c in CODES.items() if r['lender'].startswith(k))
    counters[code] = counters.get(code, 0) + 1
    r = dict(r)
    r['id'] = f'{code}-{counters[code]:03d}'
    r.setdefault('fuel', '')
    r.setdefault('brokerage_pct', '')
    if r['loan_type'] == 'consumer' or (code == 'BF' and 'maximum rate' in r.get('rate_basis', '')):
        # BFS Plus commercial also quoted at its carded maximum (Michael, 2026-11-27).
        # AF keeps the full 2% margin on every consumer deal: never dial down (Michael, 2026-11-27).
        # BFS and Plenti consumer rows were extracted as card maximum less 2%, so put the card maximum back.
        m = re.search(r'maximum (?:customer )?rate (\d+(?:\.\d+)?)%', r.get('rate_basis', ''))
        if m:
            r['rate'] = float(m.group(1))
            r['rate_basis'] = 'carded maximum rate (no dial down: AF keeps the 2% margin on consumer deals)'
    if code == 'RV':
        r['age_at_end_max'] = 20   # RACV: vehicle no older than 20 years at end of term (Michael, 2026-11-12)
    if code == 'WP' and 'Standard Application' in r['product']:
        # Westpac Standard Application = full doc (card 16 Nov 2026): older vehicles (to 10 years), renters and
        # boarders accepted with full financials (Michael, 2026-11-12). Brokerage up to 4% (our default).
        r['doc_type'] = 'full_doc'
        r['abn_months_min'], r['gst_registered'] = 24, 'Y'
    elif code == 'WP':
        # Westpac DriveXpress (Michael, 2026-11-12): low doc product, asset backed only (no renters or boarders),
        # vehicle 5 years or newer.
        r['doc_type'] = 'low_doc'
        r['asset_backed'] = 'Y'
        r['vehicle_age_max'] = 5
        r['brokerage_pct'] = 3   # Westpac Xpress special caps brokerage at 3% (Michael: quote it at 3%)
        r['abn_months_min'], r['gst_registered'] = 24, 'Y'   # 2 years ABN, GST registered (any length) (Michael, 2026-11-16)
    # Pepper tiers (Michael, 2026-11-12): A = asset backed, B = renter, C = boarder
    if code == 'PP':
        tier = 'A' if 'Tier A' in r['product'] else 'B' if 'Tier B' in r['product'] else 'C'
        r['asset_backed'] = 'Y' if tier == 'A' else 'N'
        r['residential'] = {'A': '', 'B': 'renting', 'C': 'boarding'}[tier]
    if code == 'RS' and 'electric' in r['product'].lower():
        r['fuel'] = 'hybrid,phev,bev'   # Resimac EV pricing covers fully electric, hybrid and plug-in hybrid
    note = status(code, r)
    r['status_note'] = note
    r['active'] = 'N' if note else 'Y'
    out.append(r)

# Plenti: battery EV 0.50% p.a. discount, minimum score 600. Add a fully electric copy of each active row.
extra = []
for r in out:
    if r['id'].startswith('PL-') and r['active'] == 'Y':
        e = dict(r)
        counters['PL'] += 1
        e['id'] = f"PL-{counters['PL']:03d}"
        e['fuel'] = 'bev'
        e['rate'] = round(float(r['rate']) - 0.5, 2)
        e['credit_score_min'] = max(600, int(r['credit_score_min'] or 0))
        e['product'] = r['product'] + ' (battery EV discount 0.50%)'
        extra.append(e)
out += extra

# Metro (Michael, 2026-11-12): 1% p.a. off for fully electric. Westpac DriveXpress (card 16 Nov 2026): battery electric
# and plug-in hybrid 7.08%, i.e. 1% under the 8.08% dealer rate.
extra = []
for r in out:
    is_wp_express = r['id'].startswith('WP-') and 'DriveXpress' in r['product']
    if (r['id'].startswith('MT-') or is_wp_express) and r['active'] == 'Y' and not r.get('fuel'):
        code = r['id'][:2]
        e = dict(r)
        counters[code] += 1
        e['id'] = f"{code}-{counters[code]:03d}"
        e['fuel'] = 'phev,bev' if code == 'WP' else 'bev'
        e['rate'] = round(float(r['rate']) - 1.0, 2)
        e['product'] = r['product'] + ' (electric vehicle discount 1%)'
        e['notes'] = ('EV discount 1% advised by Michael 2026-11-12, not on the card. ' if code == 'MT' else 'EV discount 1% per card. ') + r['notes']
        extra.append(e)
out += extra

# ---- Estimated credit score mappings (Michael, 2026-11-12: "just guesstimate") ----
BASE = {k: '' for k in MASTER}
def add(code, product, notes, **kw):
    counters[code] += 1
    r = dict(BASE, id=f'{code}-{counters[code]:03d}', active='Y', status_note='', loan_type='consumer',
             product=product, notes='ESTIMATED mapping, not from the card. ' + notes, source='estimate', fuel='', brokerage_pct='')
    r.update(kw)
    out.append(r)

# Latitude: strong files (800+) all get tier 1 whatever their job or living situation. Below that the
# profile matters: a stable profile (buying, owning or renting; full or part time; 6+ months in the job)
# gets the better rate, anyone else the next tier down.
LT_BANDS = [  # (score_min, score_max, stable rate, other rate)
    (800, '', 8.99, 8.99), (700, 799, 10.99, 12.99), (600, 699, 12.99, 14.99),
    (500, 599, 14.99, 17.99), (400, 499, 17.99, 22.99)]
for lo, hi, stable, other in LT_BANDS:
    lat = dict(lender='Latitude Financial Services', max_loan=200000, credit_score_min=lo, credit_score_max=hi,
               rate_basis='estimated from Finance Broker tier ranges (tiers 1 to 23)')
    if stable != other:
        add('LT', f'Motor Loan, estimated score {lo}+, stable profile',
            'Stable = buying, owning or renting; full or part time; 6+ months in job.',
            residential='buying,owning,renting', employment='full_time,part_time', job_months_min=6, rate=stable, **lat)
    add('LT', f'Motor Loan, estimated score {lo}+', 'Any profile.', rate=other, **lat)

# Angle: card rates (by vehicle age and home ownership) assumed for scores 700+, loaded below that.
for r in [x for x in out if x['id'].startswith('AN-') and x['status_note']]:
    for lo, hi, load in [(700, '', 0), (600, 699, 1.5), (500, 599, 3.0)]:
        e = {k: r.get(k, '') for k in MASTER}
        add('AN', f"{r['product']}, estimated score {lo}+",
            f'Card rate {r["rate"]}% plus {load}% estimated loading for this score band.',
            **{k: e[k] for k in ('lender', 'condition', 'vehicle_age_min', 'vehicle_age_max', 'residential')},
            credit_score_min=lo, credit_score_max=hi, rate=round(float(r['rate']) + load, 2),
            rate_basis='card rate with estimated score loading')

# ---- Lender credit policy (Michael, 2026-11-16) ----
# These override the extracted card criteria. EOT = maximum vehicle age at the end of the loan.
FTPT, CAS = ['full_time', 'part_time'], ['casual']
ALLRES = ['buying', 'owning', 'renting', 'boarding']
lst = lambda v: [x for x in str(v or '').split(',') if x]
num = lambda v: None if str(v).strip() == '' else float(v)

# partner_note is shown to partners: never name the lender in it.
def expand(r, variants):
    """Split a row into employment / living situation variants, each with its own minimum months in job."""
    res0, emp0 = lst(r['residential']) or ALLRES, lst(r['employment']) or FTPT + CAS
    made = []
    for res, emp, job, note in variants:
        rr, ee = [x for x in res0 if x in res], [x for x in emp0 if x in emp]
        if not rr or not ee:
            continue
        v = dict(r)
        v['residential'] = '' if set(rr) == set(ALLRES) else ','.join(rr)
        v['employment'] = ','.join(ee)
        v['job_months_min'] = job
        if note:
            v['partner_note'] = note
        made.append(v)
    if len(made) > 1:
        for i, v in enumerate(made):
            v['id'] = r['id'] + 'abcdefgh'[i]
    return made

def cap_eot(r, years):
    cur = num(r.get('age_at_end_max', ''))
    r['age_at_end_max'] = years if cur is None or cur > years else r['age_at_end_max']

policy, later = [], []
for r in out:
    r.setdefault('partner_note', '')
    code, lt = r['id'][:2], r['loan_type']
    if r['active'] != 'Y':
        policy.append(r)
        continue
    if code == 'MT':
        # AF always gets 0.71% off Metro commercial carded rates (Michael, 2026-11-27)
        r['rate'] = round(float(r['rate']) - 0.71, 2)
        r['rate_basis'] = 'carded rate less AF 0.71% discount; ' + r.get('rate_basis', '')
        # 2 years ABN and GST; non asset backed needs 20 to 30% deposit plus an asset or mortgage statement; EOT 12
        r['abn_months_min'], r['gst_registered'] = max(24, num(r['abn_months_min']) or 0), 'Y'
        r['gst_months_min'] = 24   # 2 years ABN and 2 years GST registration
        if r['asset_backed'] == 'N':
            r['min_deposit_pct'] = 20
            r['partner_note'] = 'Likely requirement: a 20 to 30% deposit and an asset or mortgage statement as a reference.'
        cap_eot(r, 12)
    if code == 'RS':
        # Resimac customer tiers (card, 2026-11-16): minimum GST time; non property backed is renters only (no boarders);
        # the +2% age loading starts at 16 years EOT, so unloaded rows stop at 15; score minimum is 50 higher for sole traders.
        tier = r['product'].split(' - ')[0]
        r['gst_months_min'] = {'PremiumPLUS': 36, 'Premium': 24, 'Standard': 12, 'Basic': 12}.get(tier, '')
        if r['asset_backed'] == 'N':
            r['residential'] = 'renting'
        if str(r.get('age_at_end_max')) in ('16', '16.0'):
            r['age_at_end_max'] = 15
        r['structure'] = 'company'
    if code == 'RS' and r['doc_type'] in ('low_doc', 'no_financials'):
        # Resimac low doc (and Lite doc): 2 years ABN and GST registered (Michael, 2026-11-16)
        r['abn_months_min'], r['gst_registered'] = max(24, num(r['abn_months_min']) or 0), 'Y'
    if code == 'RS':
        # Sole trader / partnership copy: same rate, Equifax minimum 50 points higher (made after all Resimac rules)
        later.append(dict(r, id=r['id'] + 't', structure='sole_trader',
                          credit_score_min=(num(r['credit_score_min']) or 0) + 50))
    if code == 'PP':
        r['gst_months_min'] = 1   # GST registered at least 1 month
        # 2 years ABN, GST registered, EOT 15, no minimum score
        r['abn_months_min'], r['gst_registered'] = max(24, num(r['abn_months_min']) or 0), 'Y'
        r['credit_score_min'] = ''
        cap_eot(r, 15)
    if code == 'BF' and lt == 'commercial':
        cap_eot(r, 20)
        if r['doc_type'] == 'low_doc':
            r['gst_months_min'] = 24   # low doc: 2 years ABN and 2 years GST
            # Low doc normally 2 years ABN and GST, but 3 months ABN can be considered with bank statements
            c = dict(r, id=r['id'] + 's', abn_months_min=3, gst_months_min='',
                     partner_note='ABN under 2 years: bank statements required for assessment.')
            later.append(c)
    if code == 'BF' and lt == 'consumer':
        if 'Tier 4 Consumer' in r['product'] and r['condition'] == 'used':
            r['active'], r['status_note'] = 'N', 'Score 400 tier is new and demo only; older vehicles go through BFS Plus'
            policy.append(r)
            continue
        policy += expand(r, [(ALLRES, FTPT, 0, ''), (ALLRES, CAS, 3, '')])
        continue
    if code == 'PL':
        # Day 1 full or part time, 6 months casual, score 525+, applicant 21+, 12 month credit file
        r['credit_score_min'] = max(525, num(r['credit_score_min']) or 0)
        policy += expand(r, [(ALLRES, FTPT, 0, ''), (ALLRES, CAS, 6, '')])
        continue
    if code == 'LT':
        cap_eot(r, 25)
        if not r['employment']:
            policy += expand(r, [(ALLRES, FTPT, 0, ''),
                                 (ALLRES, CAS, 2, 'Bank statements required for casual employment.')])
            continue
    if code == 'RV':
        # 1 month full or part time for owners, buyers and renters; boarders 3 months; casual 3 months
        policy += expand(r, [(['buying', 'owning', 'renting'], FTPT, 1, ''), (['boarding'], FTPT, 3, ''),
                             (ALLRES, CAS, 3, '')])
        continue
    policy.append(r)
out = policy + later   # bank statement copies last, so the standard row wins a tie

# Guard: no active consumer rate may be dialled down below the card (Michael, 2026-11-27)
bad = [r['id'] for r in out if r['active'] == 'Y' and r['loan_type'] == 'consumer'
       and re.search(r'dial down \(lowest|discount of up to|less up to|introducer discount', r.get('rate_basis', ''))]
assert not bad, f'consumer rows still dialled down: {bad[:10]}'

os.makedirs(os.path.join(ROOT, 'private'), exist_ok=True)
with open(os.path.join(ROOT, 'private', 'rates-master.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=MASTER, extrasaction='ignore')
    w.writeheader()
    w.writerows(out)

rates_path = os.path.join(ROOT, 'rates.json')
current = json.load(open(rates_path, encoding='utf-8'))
current.update({
    'version': 'Lender rate cards Nov 2026',
    'updated': datetime.date.today().isoformat(),
    'sample': False,
    'tiers': [{k: r.get(k, '') for k in PUBLIC} for r in out if r['active'] == 'Y'],
})
with open(rates_path, 'w', encoding='utf-8', newline='\n') as f:
    json.dump(current, f, ensure_ascii=False, separators=(',', ':'))

active = sum(r['active'] == 'Y' for r in out)
print(f'{len(out)} rows, {active} active')
for code in sorted(counters):
    print(code, counters[code], 'active', sum(1 for r in out if r['id'].startswith(code) and r['active'] == 'Y'))
