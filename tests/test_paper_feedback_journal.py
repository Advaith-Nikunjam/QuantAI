import hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from quantai.config import Config
from quantai.market import Candle,Instrument
from quantai.store import Store
from quantai.strategies import VERSIONS
from infra.paper_feedback_journal import build_journal

class FeedbackJournalTests(unittest.TestCase):
    def test_mature_actual_and_rejected_signal_feedback_without_mutations(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=Config(db=Path(directory)/'paper.sqlite3',source='coindcx',funding_rate=D('.0001'))
            store=Store(cfg);bar=1798848000;cutoff=bar+7*300+30
            actual='B-TRADE_USDT';rejected='B-REJECT_USDT';revised='B-REVISED_USDT';incomplete='B-INCOMPLETE_USDT'
            for symbol in (actual,rejected,revised,incomplete):
                store.save_instrument(Instrument(symbol,D('.01'),D('.01'),D(6),D('.00059'),D(1000),D(1)))
            with store.tx() as c:
                for symbol in (actual,rejected,revised,incomplete):
                    for t in range(bar-32*300,bar+(2 if symbol==incomplete else 7)*300,300):
                        body=Candle(t,D(100),D(102),D(98),D(100),D(10)).json()
                        c.execute('INSERT INTO archive VALUES(?,?,?,?,?)',(symbol,'5m',t,json.dumps(body),t+310))
                    for name,side in (('baseline',1),('trend',-1)):
                        c.execute('INSERT INTO strategy_signals VALUES(?,?,?,?,?,?,?,?)',(symbol,bar,name,VERSIONS[name],side,'1','fixture',bar+320))
                    state='paper_open' if symbol==actual else 'rejected'
                    c.execute('INSERT INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)',(symbol,bar,state,'fixture','1',f'entry:{symbol}:{bar}',bar+320))
                end=bar+3*300
                c.execute('INSERT INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)',(actual,end,'exit','Protective stop observed in completed bar','0',f'exit:{actual}:{end}',end+320))
                c.execute('INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason,leverage,margin,hold_policy) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(actual,1,'8','100','99','-4','1',bar,end,'Protective stop observed in completed bar',4,'200','fixed-30m'))
                # Future revision must not leak into original entry context.
                c.execute('INSERT INTO ingestion_conflicts VALUES(?,?,?,?)',(revised,'5m',bar+300,bar+630))
            digest=lambda:hashlib.sha256(cfg.db.read_bytes()).hexdigest()
            before=digest();result=build_journal(cfg,cutoff)
            self.assertEqual(before,digest())
            self.assertEqual(len(result['actual_paper_trades']),1)
            row=result['actual_paper_trades'][0]
            self.assertTrue(row['eligible_for_research_training'])
            self.assertEqual(row['exit_class'],'stop')
            self.assertEqual(D(row['net_bps']),D(-50))
            self.assertEqual(row['label_available_at'],end+320)
            self.assertEqual(row['eligible_after'],cutoff)
            self.assertIsNotNone(row['excursions'])
            shadow=result['hypothetical_signal_outcomes']
            self.assertEqual(len(shadow),4)
            self.assertEqual({x['side'] for x in shadow if x['symbol']==rejected},{1,-1})
            self.assertTrue(all(x['original_decision']=='rejected' for x in shadow if x['symbol']==rejected))
            self.assertTrue(all(x['label_available_at']>=bar+7*300 and x['eligible_after']==cutoff for x in shadow))
            self.assertEqual(result['excluded_counterfactuals'],{'outcome_missing_candles':1,'outcome_revision_known_as_of_cutoff':1})
            copy=Path(directory)/'copy.sqlite3';shutil.copy2(cfg.db,copy)
            self.assertEqual(build_journal(replace(cfg,db=copy),cutoff)['run_id'],result['run_id'])
            earlier=build_journal(cfg,bar+3*300+330)
            self.assertFalse(earlier['hypothetical_signal_outcomes'])
            with store.tx() as c:
                c.execute("UPDATE trades SET reason='Degraded observation recovery; Protective stop observed in completed bar'")
            flagged=build_journal(cfg,cutoff)['actual_paper_trades'][0]
            self.assertEqual(flagged['net_inr'],'-4')
            self.assertFalse(flagged['eligible_for_research_training'])
            self.assertIn('degraded_execution_observation',flagged['quality_flags'])

if __name__=='__main__':unittest.main()
