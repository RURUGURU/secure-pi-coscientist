import { FileText } from "lucide-react";
import { newestReport } from "../lib/eventModel.js";
import { StatusPill } from "./Primitives.jsx";

export function ReportPanel({ events }) {
  const report = newestReport(events);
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
      <div className="report-section-list">
        {(report.sections || []).map((section, index) => (
          <div className="report-section" key={`${section.card_id || "section"}-${index}`}>
            <strong>{section.title || section.card_id}</strong>
            <span>{section.summary}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
