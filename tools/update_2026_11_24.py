"""Rate card update 24 Nov 2026: Metro commercial (base down 0.25%), Westpac 23 Nov 2026, new Metro consumer card.
Edits private/sources in place (keeps .bak copies). Run once: python -I tools/update_2026_11_24.py
"""
import json, os, shutil

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'private', 'sources')
load = lambda f: json.load(open(os.path.join(SRC, f), encoding='utf-8'))
def save(f, rows):
    p = os.path.join(SRC, f)
    shutil.copy(p, p.replace('.json', '.before-2026-11-24.json.bak')) if os.path.exists(p) else None
    json.dump(rows, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# ---- Metro commercial: card 24/11/2026, base >$20K 8.60 -> 8.35 and $10K-$20K 9.40 -> 9.15, loadings unchanged ----
a = load('group_a.json')
for r in a:
    if r['lender'].startswith('Metro'):
        r['rate'] = round(float(r['rate']) - 0.25, 2)
        r['source'] = 'Commercial Rate Sheet 24112026-1.pdf p1'
        r['notes'] = 'Card 24/11/2026: base 8.35% (>$20K) and 9.15% ($10K to $20K), loadings unchanged. ' + r['notes']
save('group_a.json', a)

# ---- Westpac: Broker Rate Bulletin 23 Nov 2026 ----
d = load('group_d.json')
new_rates = {'DriveXpress, eligible': 7.84, 'DriveXpress, private': 8.36,
             'Standard Application, motor vehicles (cars': 8.60, 'Standard Application, motor vehicles 5 to 10': 9.35}
for r in d:
    if r['lender'].startswith('Westpac'):
        key = next(k for k in new_rates if r['product'].startswith(k))
        r['rate'] = new_rates[key]
        r['source'] = 'Westpac Equipment Finance Rate Card 23.11.2026 (1).pdf p1'
        r['notes'] = r['notes'].replace('16 Nov 2026', '23 Nov 2026').replace('7.08%', '6.84%')
        if 'Standard' in r['product'] and '5 to 10' in r['product']:
            r['rate_basis'] = 'Standard application rate 8.60% plus 0.75% for vehicles 5 to 10 years old, brokerage max 4%'
save('group_d.json', d)

# ---- Metro consumer: new card 24/11/2026 ----
CARD = {  # profile: (residential, score_min, score_max, [new/demo to 2 yrs, 3 to 5 yrs, 6+ yrs])
    'Property owner': ('buying,owning', 500, '', [9.34, 10.24, 11.04]),
    'Non property owner Tier 1': ('renting', 750, '', [10.34, 11.24, 12.04]),
    'Non property owner Tier 2': ('renting', 600, 749, [11.24, 12.14, 12.94]),
    'Non property owner Tier 3': ('renting', 500, 599, [13.14, 14.24, 14.84]),
    'Boarder (automatically Tier 3)': ('boarding', 500, '', [13.14, 14.24, 14.84]),
}
AGES = [('New/demo to 2 years', '', 0, 2), ('3 to 5 years', 'used', 3, 5), ('6+ years', 'used', 6, '')]
EMP = [('full_time,part_time', 0), ('casual', 12)]   # FT/PT passed probation or new with industry continuity; casual 12 months
common = ('Metro CF consumer card 24/11/2026. Motor vehicles only, passenger and light commercial to 4.5T GVM. Loans $5,000 to $250,000, '
          '12 to 84 months, max 15 years old at end of term. Minimum Equifax 500. Commission dial down up to 2% below carded rate '
          '(lowest shown). Tier 3 and first time applicants need bank statements. Tier 3: max NAF $50,000, no balloon, LVR <110%. '
          'Tier 1 LVR <140% dealer / <130% private, Tier 2 <130%. Upgrades with $40k evidenced savings not modelled. '
          'Not modelled: first time lend (under 25, max $50k), learner max $35k, visa rules, defaults.')
rows = []
for prof, (res, smin, smax, rates) in CARD.items():
    tier3 = 'Tier 3' in prof
    for (age_label, cond, amin, amax), card_rate in zip(AGES, rates):
        for emp, job in EMP:
            rows.append(dict(
                lender='Metro Consumer Finance', product=f'Consumer, {prof}, {age_label}', source='Consumer Rate Sheet 2411.pdf p1-2',
                loan_type='consumer', condition=cond, vehicle_age_min=amin, vehicle_age_max=amax, age_at_end_max=15,
                credit_score_min=smin, credit_score_max=smax, residential=res, employment=emp, job_months_min=job,
                asset_backed='', gst_registered='', comparable_credit='', abn_months_min='', min_deposit_pct='',
                min_loan=5000, max_loan=50000 if tier3 else 250000, min_term_months=12, max_term_months=84,
                max_residual_pct=0 if tier3 else '', doc_type='', rate=round(card_rate - 2, 2),
                rate_basis=f'carded {card_rate}% less up to 2% dial down (lowest shown)',
                partner_note='Bank statements required.' if tier3 else '', notes=common))
            if age_label.startswith('New'):
                # MetroEco: 1% off new electric vehicles up to $91,661
                rows.append(dict(rows[-1], condition='new', vehicle_age_min=0, vehicle_age_max=0, fuel='bev',
                                 max_loan=min(rows[-1]['max_loan'], 91661), rate=round(card_rate - 3, 2),
                                 product=rows[-1]['product'] + ', MetroEco electric 1% discount',
                                 rate_basis=f'carded {card_rate}% less 1% MetroEco less up to 2% dial down (lowest shown)'))
save('group_e.json', rows)
print('metro commercial', sum(r['lender'].startswith('Metro') for r in a), 'westpac', sum(r['lender'].startswith('Westpac') for r in d), 'metro consumer', len(rows))
