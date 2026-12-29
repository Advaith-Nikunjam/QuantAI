import io
import tempfile
import unittest
import zipfile

import numpy as np
import pandas as pd

from .download import parse_archive,month_bounds
from .examples import Costs,FEATURES,build_examples,features_and_votes,outcome
from .train import nonoverlap,split_chronological

def candles(n=140):
    ts=1735689600+np.arange(n)*300
    close=100+np.arange(n)*.07+np.sin(np.arange(n)/3)*2
    return pd.DataFrame(dict(ts=ts,open=close,high=close+.1,low=close-.1,close=close,volume=100+np.arange(n)%17))

class TestResearchLab(unittest.TestCase):
    def test_archive_schema(self):
        start,_=month_bounds("2025-01")
        f="BTCUSDT-5m-2025-01.zip"
        payload=f"{start},100,101,99,100,20,{start+299999},0,0,0,0,0\n"
        def zipped(s):
            b=io.BytesIO()
            with zipfile.ZipFile(b,"w") as z:z.writestr(f.replace(".zip",".csv"),s)
            return b.getvalue()
        parsed=parse_archive(zipped(payload),f,"2025-01")
        self.assertEqual(int(parsed.ts.iloc[0]),start//1000)
        with self.assertRaises(ValueError):parse_archive(zipped(payload+payload),f,"2025-01")
        with self.assertRaises(ValueError):parse_archive(zipped(payload.replace(",101,99,",",90,99,")),f,"2025-01")

    def test_stop_first_and_no_entry_bar_exit(self):
        b=candles(10)
        b.loc[:,["open","high","low","close"]]=[100,100.1,99.9,100]
        b.loc[1,["high","low"]]=[105,95] # entry bar range ignored
        b.loc[2,["high","low"]]=[103,97] # both future barriers hit
        state,net,end=outcome(b,[1],[1],Costs())
        self.assertEqual(state[0],-1)
        self.assertLess(net[0],-.008)
        self.assertEqual(end[0],b.ts.iloc[2]+300)
        state,net,end=outcome(b,[1],[-1],Costs())
        self.assertEqual(state[0],-1)
        self.assertLess(net[0],-.008)

    def test_time_and_costs(self):
        b=candles(10)
        b.loc[:,["open","high","low","close"]]=[100,100.1,99.9,100]
        state,net,end=outcome(b,[1],[1],Costs())
        self.assertEqual(state[0],2)
        self.assertEqual(end[0],b.ts.iloc[7]+300)
        self.assertLess(net[0],0)

    def test_future_cannot_change_features(self):
        b=candles(140)
        f,v,s=features_and_votes(b)
        mutated=b.copy()
        mutated.loc[101:,["open","high","low","close"]]*=3
        f2,v2,s2=features_and_votes(mutated)
        pd.testing.assert_frame_equal(f.loc[:100],f2.loc[:100])
        pd.testing.assert_frame_equal(v.loc[:100],v2.loc[:100])
        pd.testing.assert_frame_equal(s.loc[:100],s2.loc[:100])
        rows=build_examples(b,"BTCUSDT",Costs())
        self.assertTrue(len(rows)>0)
        rows2=build_examples(mutated,"BTCUSDT",Costs())
        a=rows[rows.entry_ts<=b.ts.iloc[100]+300].reset_index(drop=True)
        q=rows2[rows2.entry_ts<=b.ts.iloc[100]+300].reset_index(drop=True)
        self.assertTrue(len(a)>0)
        pd.testing.assert_frame_equal(a[["entry_ts","strategy",*FEATURES]],q[["entry_ts","strategy",*FEATURES]])

    def test_gaps_reset_history_and_exclude_forward_labels(self):
        b=candles(170).drop(index=90).reset_index(drop=True)
        r=build_examples(b,"BTCUSDT",Costs())
        gap=1735689600+90*300
        # No label can reach the missing candle; no feature crosses it.
        self.assertFalse(((r.entry_ts<=gap)&(r.label_end>gap)).any())
        self.assertFalse(((r.entry_ts>gap)&(r.entry_ts<gap+60*300)).any())

    def test_purged_global_split(self):
        t=np.arange(3000)*300+1735689600
        r=pd.DataFrame({"entry_ts":np.repeat(t,2),"label_end":np.repeat(t,2)+1800,"profitable":np.tile([0,1],len(t))})
        parts,cuts=split_chronological(r)
        for left,right in zip(parts,parts[1:]):
            self.assertLess(left.label_end.max(),right.entry_ts.min())
            self.assertFalse(set(left.entry_ts)&set(right.entry_ts))

    def test_one_per_symbol_and_two_slots(self):
        r=pd.DataFrame({"symbol":["A","A","B","C","A"],"strategy":["baseline","trend","trend","trend","trend"],
                        "entry_ts":[100,100,100,100,2200],"label_end":[1900,1900,1900,1900,4000],
                        "exit_ts":[400]*5})
        chosen=nonoverlap(r,[.8,.9,.7,.6,.9],.5)
        self.assertEqual(chosen.index.tolist(),[1,2,4])

if __name__=="__main__":
    unittest.main()
