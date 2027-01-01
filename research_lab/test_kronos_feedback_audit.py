"""No future outcomes enter the day-level learner; ranking is portfolio-bounded."""
import unittest
import numpy as np
import pandas as pd
from .kronos_feedback_audit import CONTEXT,FORECAST, choose, feedback_replay, metrics

class FeedbackAuditTests(unittest.TestCase):
    def synthetic_feedback(self):
        rows=[]
        for w in range(4):
            for j in range(2):
                t=(1000+w*20+j)*86400
                for sym in ('BTCUSDT','ETHUSDT','SOLUSDT'):
                    for s in (1,-1):
                        features={k:.01*(i+1)*s for i,k in enumerate(CONTEXT+FORECAST)}
                        features['side']=s
                        rows.append({**features,'window':w,'decision_ts':t,'label_end':t+3900,'symbol':sym,'exit_ts':t+1800,'net_bps':s*50-20,'stress_bps':s*50-40,'exit_state':1 if s>0 else -1})
        return pd.DataFrame(rows)
    def test_retraining_uses_only_mature_labels(self):
        r=self.synthetic_feedback();out,log,pred=feedback_replay(r)
        self.assertGreater(len(log),1)
        self.assertTrue(all(x['latest_label_end']<=x['cutoff'] for x in log))
        self.assertLess(log[0]['training_labels'],log[-1]['training_labels'])
        # Only change labels for the first evaluation day. Scores for that day
        # cannot change; later training may react when those labels mature.
        p=pred.iloc[0].decision_ts;r.loc[r.decision_ts==p,'net_bps']=999
        _,_,again=feedback_replay(r)
        cols=['context_adaptive','kronos_context_adaptive','context_frozen','kronos_context_frozen']
        np.testing.assert_allclose(pred[pred.decision_ts==p][cols],again[again.decision_ts==p][cols])
    def test_cap_and_abstain(self):
        r=self.synthetic_feedback().iloc[:6];selected=choose(r,[1,2,3,4,5,-1]);self.assertEqual(len(selected),2);self.assertEqual(selected.symbol.nunique(),2)
        self.assertEqual(len(choose(r,[-1]*6)),0)
    def test_zero_return_reference(self):
        m=metrics([.1,-.1],[0,0]);self.assertIsNone(m['direction_accuracy']);self.assertIsNone(m['correlation']);self.assertEqual(m['mae_bps'],1000)
