import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class PresenceCalculatorTests(unittest.TestCase):
    def test_application_anniversaries_preserve_leap_days(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        sources = {
            "calendar": (ROOT / "assets/js/day-calendar.js").read_text(),
            "rule": (ROOT / "assets/js/rules/presence.js").read_text(),
        }
        harness = r'''
const assert = require('node:assert/strict'), vm = require('node:vm');
const sources = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
// Use the production date helpers without mounting the browser calendar.
const helpers = sources.calendar.slice(sources.calendar.indexOf('  var DAY ='), sources.calendar.indexOf('  var locale ='));
const sandbox = {window: {}, Set};
vm.runInNewContext(helpers + ';this.dateHelpers = D;', sandbox);
vm.runInNewContext(sources.rule, sandbox);
const D = sandbox.dateHelpers, rule = sandbox.window.AtlasDaysRules.presence;
const day = iso => {const p = iso.split('-').map(Number);return D.fromParts(...p);};
const trip = (a,b) => ({country:'NZ',start:day(a),end:day(b)});
function context(on, before=true, perYear=240) {
  return {D,today:day(on),settings:{checkOn:on,before,perYear,need:1350,country:'NZ'},
    text:(key,args)=>args?.n===undefined?key:`${key}:${args.n}`,dayMonth:D.iso,
    dateRange:(a,b)=>`${D.iso(a)}/${D.iso(b)}`,yearSpan:(a,b)=>`${a}-${b}`,tone:()=> 'normal'};
}
let c=context('2025-03-01'), range=rule.range(c);
assert.equal(D.iso(range.from),'2020-03-01');
assert.equal(D.iso(range.to),'2025-02-28');
assert.equal(rule.evaluate([trip('2020-02-29','2020-02-29')],c).meter.days,0);
assert.equal(rule.evaluate([trip('2025-03-01','2025-03-01')],c).meter.days,0);
c=context('2026-03-01');
let result=rule.evaluate([trip('2024-02-29','2024-02-29')],c);
assert.equal(result.controls.find(x=>x.key==='year2').value,'0 / 240');
assert.equal(result.controls.find(x=>x.key==='year3').value,'1 / 240');
// Full presence must put every day in exactly one yearly row, including
// leap-day applications under the date helper's clamped-anniversary convention.
for(const on of ['2025-03-01','2026-03-01','2028-02-29','2026-09-07']) {
  c=context(on);range=rule.range(c);
  result=rule.evaluate([{start:range.from,end:range.to,country:'NZ'}],c);
  const yearCounts=result.controls.filter(x=>/^year\d$/.test(x.key)).map(x=>Number(x.value.split(' / ')[0]));
  assert.equal(yearCounts.reduce((a,b)=>a+b,0),result.meter.days,on);
  assert(yearCounts.every(n=>n===365||n===366),on);
}
// The included-check-date mode keeps its existing five-year bounds.
c=context('2026-03-01',false,0);range=rule.range(c);
assert.equal(D.iso(range.from),'2021-03-02');
assert.equal(D.iso(range.to),'2026-03-01');
// before=true without annual rows uses the same exclusive application date.
c=context('2025-03-01',true,0);
assert.equal(D.iso(rule.range(c).from),'2020-03-01');
assert.equal(rule.evaluate([trip('2024-02-28','2024-03-01'),trip('2024-02-29','2024-03-01')],c).meter.days,3);
'''
        for timezone in ("UTC", "America/New_York", "Pacific/Auckland"):
            result = subprocess.run(
                [node, "-e", harness], input=json.dumps(sources), text=True,
                capture_output=True, env={**os.environ, "TZ": timezone}, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
