import { Link } from "react-router-dom";
import { FileSpreadsheet, UploadCloud } from "lucide-react";
import { useApp } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Empty } from "@/components/ui/feedback";
import { Card } from "@/components/ui/card";
import { when } from "@/lib/format";

export function NoAnalysis({ next }: { next: string }) {
  const { analyses, setAnalysisId } = useApp();
  return (
    <div className="mx-auto max-w-3xl">
      <Card className="fade-in">
        <Empty
          icon={<FileSpreadsheet className="h-5 w-5" />}
          title={analyses.length ? "Pick an analysis to open this page" : "No analysis yet"}
          body={analyses.length ? "Choose one of your previous analyses below, or upload a new workbook." : "Upload an Excel or CSV file to build the dashboard, calculations, insights and report."}
          action={<Link to="/upload"><Button variant="primary"><UploadCloud className="h-4 w-4" /> Upload a file</Button></Link>}
        />
        {analyses.length > 0 && (
          <div className="border-t border-line">
            {analyses.slice(0, 8).map((a) => (
              <button
                key={a.id}
                onClick={() => setAnalysisId(a.id)}
                className="flex w-full items-center justify-between gap-3 border-b border-line px-4 py-2.5 text-left last:border-0 hover:bg-panel2"
              >
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium">{a.filename}</span>
                  <span className="block text-[11px] text-muted">{when(a.created_at)} · {a.sheets?.length ?? 0} sheet(s)</span>
                </span>
                <span className="text-[11px] text-accent">Open →</span>
              </button>
            ))}
          </div>
        )}
      </Card>
      <p className="mt-3 text-center text-[11px] text-muted">You were heading to {next}.</p>
    </div>
  );
}
