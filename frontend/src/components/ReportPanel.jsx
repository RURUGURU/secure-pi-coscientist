import { BarChart3, Download, FileCheck2, FileText, ListChecks, Printer, ShieldCheck } from "lucide-react";
import { formatMetricValue, newestReport, reportMetricRows, reportOverview } from "../lib/eventModel.js";
import { IconBadge, StatusPill } from "./Primitives.jsx";

function ReportStat({ icon, label, value }) {
  return (
    <div className="report-stat">
      <IconBadge icon={icon} />
      <span>
        <strong>{value}</strong>
        <small>{label}</small>
      </span>
    </div>
  );
}

export function ReportPanel({ events, onDownloadJson, onDownloadMarkdown, onDownloadHtml, onPrintPdf }) {
  const report = newestReport(events);
  const overview = reportOverview(events);
  const metricRows = reportMetricRows(events);
  if (!report) {
    return (
      <div className="report-empty">
        <FileText size={28} />
        <p>승인된 worker step을 실행한 뒤 final report를 생성합니다.</p>
      </div>
    );
  }
  return (
    <div className="report-card">
      <div className="report-title-row">
        <h3>{report.title || "Public report"}</h3>
        <StatusPill tone={report.status === "ok" ? "success" : "warning"}>{report.status || "ready"}</StatusPill>
      </div>
      <p>{report.summary}</p>

      <div className="report-overview-grid" aria-label="Public report summary">
        <ReportStat icon={FileCheck2} label="public source cards" value={overview.sourceCards} />
        <ReportStat icon={ListChecks} label="report sections" value={overview.sections} />
        <ReportStat icon={BarChart3} label="public metrics" value={overview.metrics} />
        <ReportStat icon={ShieldCheck} label="caveats" value={overview.caveats} />
      </div>

      {metricRows.length > 0 ? (
        <div className="report-metric-table">
          <div className="report-subhead">
            <strong>Public Metric Summary</strong>
            <span>validator-approved report fields only</span>
          </div>
          <table>
            <thead>
              <tr>
                <th>Source</th>
                <th>Metric</th>
                <th>Value</th>
              </tr>
            </thead>
            <tbody>
              {metricRows.map((row) => (
                <tr key={`${row.source}-${row.metric}`}>
                  <td>{row.source}</td>
                  <td>{row.metric}</td>
                  <td>{formatMetricValue(row.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <div className="report-subhead">
        <strong>Report Sections</strong>
        <span>public-safe evidence returned from the secure worker</span>
      </div>
      <div className="report-section-list">
        {(report.sections || []).map((section, index) => (
          <div className="report-section" key={`${section.card_id || "section"}-${index}`}>
            <strong>{section.title || section.card_id}</strong>
            <span>{section.summary}</span>
          </div>
        ))}
      </div>
      <div className="report-export-grid">
        <button type="button" className="primary" onClick={onDownloadMarkdown}>
          <Download size={15} />
          Markdown
        </button>
        <button type="button" onClick={onDownloadHtml}>
          <FileText size={15} />
          HTML
        </button>
        <button type="button" onClick={onPrintPdf}>
          <Printer size={15} />
          Print / PDF
        </button>
        <button type="button" onClick={onDownloadJson}>
          JSON
        </button>
      </div>
    </div>
  );
}
