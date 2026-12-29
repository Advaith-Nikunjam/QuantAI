import unittest
import numpy as np
import pandas as pd
from .return_labels import policy_levels,label_policy,build_rows,Friction,RETURN_FEATURES
from .return_train import pick,split,unix,BOUNDS,block_lower,stats,prediction_metrics
from .test_lab import candles

class TestReturnWave(unittest.TestCase):
    def flat(self,n=50):
        b=candles(n)
        b.loc[:,["open","high","low","close"]]=[100,100.01,99.99,100]
        return b

    def test_v2_conservative_same_bar_and_entry_candle(self):
        b=self.flat()
        b.loc[2,["high","low"]]=[107,93]
        b.loc[3,["high","low"]]=[103,97]
        for s in (1,-1):
            r=label_policy(b,[2],[s],[.003],"v2_proxy",Friction())
            self.assertEqual(r["state"].tolist(),[-1])
            self.assertEqual(r["exit_ts"][0],b.ts.iloc[3]+300)
            self.assertLess(r["net"][0],-.008)

    def test_v2_time_extension_and_cap(self):
        b=self.flat()
        for j in range(3,22):
            c=100+min(j-2,6)*.1+max(j-8,0)*.02
            b.loc[j,["open","high","low","close"]]=[c,c+.01,c-.01,c]
        cost=Friction(fee=0,slip=0,funding=0)
        r=label_policy(b,[2],[1],[.003],"v2_proxy",cost)
        self.assertEqual(r["state"].tolist(),[2])
        self.assertEqual(r["exit_ts"][0],b.ts.iloc[20]+300)
        r=label_policy(self.flat(),[2],[1],[.003],"v2_proxy",cost)
        self.assertEqual(r["exit_ts"][0],b.ts.iloc[8]+300)

    def test_atr_clamps_and_stress(self):
        stop,tp,h=policy_levels("atr_60",np.array([.0001,.004,.05]))
        np.testing.assert_allclose(stop,[.006,.01,.025])
        np.testing.assert_allclose(tp,stop*2.2)
        self.assertEqual(h,12)
        b=self.flat()
        a=label_policy(b,[2],[1],[.003],"atr_60",Friction())
        z=label_policy(b,[2],[1],[.003],"atr_60",Friction(.001,.002,.001))
        self.assertLess(z["net"][0],a["net"][0])
        self.assertEqual(a["exit_ts"][0],b.ts.iloc[14]+300)

    def test_feature_causality_and_dedup(self):
        b=candles(330);mut=b.copy()
        mut.loc[241:,["open","high","low","close"]]*=2
        a=build_rows(b,"BTCUSDT")
        z=build_rows(mut,"BTCUSDT")
        self.assertFalse(a.duplicated(["symbol","entry_ts","side"]).any())
        cols=["symbol","entry_ts","side",*RETURN_FEATURES]
        left=a[a.entry_ts<=b.ts.iloc[240]+300][cols].reset_index(drop=True)
        right=z[z.entry_ts<=b.ts.iloc[240]+300][cols].reset_index(drop=True)
        self.assertGreater(len(left),0)
        pd.testing.assert_frame_equal(left,right)

    def test_pick_does_not_use_future_exit(self):
        rows=pd.DataFrame({"symbol":["A","A","B","C","A"],"side":[1,-1,1,1,1],
                           "entry_ts":[100,100,100,100,6000],"strategy_baseline":[1,0,1,1,1],
                           "v2_proxy_exit_ts":[400]*5})
        score=[.2,.3,.25,.15,.2]
        p=pick(rows,score,.1,"v2_proxy")
        self.assertEqual(p.index.tolist(),[1,2,4])
        rows["v2_proxy_exit_ts"]=999999
        self.assertEqual(pick(rows,score,.1,"v2_proxy").index.tolist(),[1,2,4])

    def test_purged_boundaries(self):
        t=np.arange(unix(BOUNDS[0]),unix(BOUNDS[-1]),1800)
        rows=pd.DataFrame({"entry_ts":t,"label_end":t+10800})
        parts=split(rows)
        for l,r in zip(parts,parts[1:]):
            self.assertLess(l.label_end.max(),r.entry_ts.min())

    def test_constant_float32_prediction_serializable(self):
        m=prediction_metrics(np.linspace(-1,1,10000),np.full(10000,np.float32(.17)),0)
        self.assertIsNone(m["pearson"])

    def test_block_bootstrap_clustered_constant(self):
        n=40
        picked=pd.DataFrame({"entry_ts":1735689600+np.arange(n)*86400,
                             "v2_proxy_stress_r":np.full(n,.1)})
        self.assertAlmostEqual(block_lower(picked,"v2_proxy"),.1)

if __name__=="__main__":unittest.main()
