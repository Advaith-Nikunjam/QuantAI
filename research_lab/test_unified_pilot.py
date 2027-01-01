import unittest
import numpy as np
import pandas as pd
from .unified_pilot import planned_candidates, choose, LOOKBACK, HORIZON, SYMBOLS, outcomes, FORECAST_FLOOR

class UnifiedPilotTest(unittest.TestCase):
    def bars(self):
        c=100+np.arange(360)*.03
        return {s:pd.DataFrame({'ts':np.arange(len(c))*300+1800000000,'open':c,'high':c+.1,'low':c-.1,'close':c,'volume':100.}) for s in SYMBOLS}
    def test_point_in_time(self):
        bars=self.bars();a=planned_candidates(bars);self.assertTrue(a)
        first=a[0][1];self.assertGreaterEqual(first,LOOKBACK-1)
        for b in bars.values():b.loc[first+1:,'close']=1
        self.assertEqual([r for r in a if r[1]==first],[r for r in planned_candidates(bars) if r[1]==first])
    def test_rank_and_cap(self):
        items=[{'symbol':s,'index':130,'side':1,'atr':.001,'forecast':FORECAST_FLOOR+v} for s,v in zip(SYMBOLS,[.002,.001,.004,-.001])]
        selected=choose(items,True);self.assertEqual([r['symbol'] for r in selected],[SYMBOLS[2],SYMBOLS[0]])
        self.assertEqual(len(choose(items,False)),2)
        self.assertEqual(outcomes(self.bars(),[]),{'trades':0,'symbols':{}})
        self.assertEqual(outcomes(self.bars(),selected)['trades'],2)
