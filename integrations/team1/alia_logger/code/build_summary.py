from pathlib import Path
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,Spacer,PageBreak
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
R=Path(__file__).resolve().parents[1]
pdfmetrics.registerFont(TTFont('DV','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
pdfmetrics.registerFont(TTFont('DV-Bold','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'))
pdfmetrics.registerFontFamily('DV',normal='DV',bold='DV-Bold',italic='DV',boldItalic='DV-Bold')
s=getSampleStyleSheet()
for n,size,leading in [('B',9.5,13),('C',9,12),('H',14,18)]:
 s.add(ParagraphStyle(name=n,fontName='DV-Bold' if n=='H' else 'DV',fontSize=size,leading=leading,spaceAfter=8))
a=[]
def p(t):a.append(Paragraph(t,s['B']))
def h(t):a.append(Paragraph(t,s['H']))
def table(rows,widths=[139,372]):
 t=Table([[Paragraph(str(c),s['C']) for c in row] for row in rows],colWidths=widths,repeatRows=1)
 t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E5F1F0')),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#CBD5DA')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7)]))
 a.append(t);a.append(Spacer(1,9))
p('<b>SDP II | Alia logger integration | 28 September 2026</b>')
h('Task Test the logger simulator with the hybrid model')
p('<b>Purpose</b> Check that simulated hourly readings can pass through data-quality checks and generate forecasts while real KU logger data are unavailable.')
table([['Step / contribution','Important details'],['Taken from Alia','Original simulator and handoff PDF retained. Reused her hourly profile, weekday/weekend adjustment, noise and drift functions. Her forecast_pipeline_v2.py was not supplied; our existing hybrid pipeline was used.'],['Data meaning','Entirely synthetic energy; not measured KU demand. No fitted calibration evidence accompanied the simulator.'],['Clock correction','Added offset-aware UTC interval-end timestamps. Only completed hours are generated. Asia/Dubai is the chosen profile/model clock; immediate reading availability is assumed.'],['History preparation','Generated 2,400 hours (100 days), then advanced two hours to 2,402. Default 48 hours is insufficient for the model\'s 168-hour history and evaluation blocks.'],['Hybrid model','Rule checks + Isolation Forest + quantile gradient boosting + chronological interval calibration. Checked 1-, 6- and 24-hour-ahead individual hourly energy.'],['Controlled comparison','Four fixed policies: rules only, flag only, and two replacement thresholds. Flag-only remains the reporting control; unusual readings are not automatically removed.'],['Evaluation setting','Separate 14-day validation, calibration and test blocks; 336 test origins per horizon. Reduced software-test model search (30 boosting iterations), not final model tuning.']])
p('<b>Status / outcome</b> Synthetic feed-to-forecast integration passed. This is a bounded, reproducible batch/replay test, not a continuously connected live service.')
h('Task Check the input and forecast boundaries')
table([['Check','Result'],['Feed behavior','Original healthy serial rerun adds no duplicates. Adapted replay preserves history when advanced two hours and is independent of host timezone.'],['Invalid input','Invalid peak scales rejected; injected negative energy excluded from the reference; duplicate timestamps rejected. These are rule tests, not measured fault-detection accuracy.'],['Forecast checks','Flag-only matches the rules-only forecast control. Latest forecasts target future hours at all three horizons. Nine integration checks passed.']])
a.append(PageBreak())
h('Task Evaluate the synthetic integration run')
p('<b>Purpose</b> Confirm that error and uncertainty outputs are generated and calculated correctly. These numbers describe this simulated software test only.')
table([['Horizon','MAE\n(kWh)','RMSE\n(kWh)','sMAPE','80% coverage','Mean width\n(kWh)'],['1 hour','0.880','1.131','40.11%','77.38%','5.261'],['6 hours','0.942','1.180','41.39%','79.46%','5.082'],['24 hours','0.992','1.242','37.94%','78.87%','4.946']],[62,70,74, 70,110,125])
table([['Interpretation','Important result'],['Against SDP I','Selected SDP I RMSE: 0.492 / 0.929 / 1.382 kWh for 1 / 6 / 24 hours. Hybrid loses at 1 and 6 hours; improves RMSE by 10.14% at 24 hours. This does not establish a better real-world model.'],['Uncertainty','Coverage is below the 80% target at all three horizons. Calibration selected zero extra widening, so calibrated and raw widths coincide. Reported widths are substantial relative to forecast errors; coverage alone is not enough.'],['Independent verification','Recomputed MAE, RMSE, sMAPE, interval coverage and width across all 12 policy/horizon groups. Checked interval order, chronological fit/calibration/test boundaries and availability for latest forecasts. Passed.'],['Anomaly interpretation','Isolation Forest identifies unusual patterns. No independent fault labels exist here; precision and recall for real errors cannot be claimed.']])
p('<b>Status / outcome</b> Metric calculation and pipeline execution verified. Synthetic results remain separate from previous ACN and UrbanEV experiments; no new real-data accuracy improvement is claimed.')
h('What this completes and what remains')
table([['Completed now','Still required'],['Alia simulator review; explicit simulated-feed contract; reproducible extension test; hybrid execution; input checks; saved forecasts and uncertainty results.','Scheduled incremental operation, stale/missing-feed handling, robust restart/concurrency behavior, Team 2/dashboard connection and validation on measured KU data.'],['Original source files preserved. Separate adapter and all test evidence included.','Alia\'s outstanding preparation/provenance answers remain necessary. This test does not complete cross-site, investment or planning-regret validation.']])
p('<b>Files</b> Open START_HERE.md in the code package for instructions. feed_contract.json lists assumptions; checks.json and independent_verification.json record verification. Latest forecasts and all policy metrics are included.')
def foot(c,d):
 c.setFont('DV',7);c.drawString(42,23,'SYNTHETIC SOFTWARE TEST | No measured KU accuracy or live deployment claim');c.drawRightString(553,23,str(d.page))
SimpleDocTemplate(str(R/'Logger_Integration_Summary.pdf'),pagesize=A4,leftMargin=42,rightMargin=42,topMargin=32,bottomMargin=40).build(a,onFirstPage=foot,onLaterPages=foot)
