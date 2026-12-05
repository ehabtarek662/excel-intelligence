import { useEffect, useState } from "react";
import { Bot, Check, Cpu, Eye, EyeOff, Lock, Plug, Save, ShieldCheck, Trash2 } from "lucide-react";
import { api, type AISettings, type Config } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input, Label, Select, Switch } from "@/components/ui/input";
import { Alert, Spinner, toast } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";

export default function Settings() {
  const [ai, setAi] = useState<AISettings | null>(null);
  const [key, setKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [config, setConfig] = useState<Config | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => {
    api.settings().then((s) => setAi(s.ai)).catch(() => toast.error("Could not load settings."));
    api.config().then(setConfig).catch(() => undefined);
  }, []);

  async function save() {
    if (!ai) return;
    setSaving(true);
    try {
      const r = await api.saveSettings({ ...ai, api_key: key || undefined });
      setAi(r.ai);
      setKey("");
      toast.ok("Settings saved.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not save.");
    } finally { setSaving(false); }
  }

  async function runTest() {
    setTesting(true);
    setTest(null);
    try { setTest(await api.testAI()); } catch (e) { setTest({ ok: false, message: e instanceof Error ? e.message : "Test failed." }); }
    finally { setTesting(false); }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Settings</h1>
        <p className="mt-0.5 text-[12.5px] text-muted">The AI layer is optional. Everything else works without it.</p>
      </div>

      <Card>
        <CardHeader title={<span className="flex items-center gap-2"><Bot className="h-4 w-4 text-accent" /> AI provider</span>} sub="Used only to rewrite sentences and to understand questions. Numbers always come from the engine." />
        <CardBody className="space-y-3">
          {!ai ? <Spinner label="Loading…" /> : (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <Label htmlFor="provider">Provider</Label>
                  <Select id="provider" value={ai.provider} onChange={(e) => setAi({ ...ai, provider: e.target.value })}>
                    <option value="none">None (rules only)</option>
                    <option value="ollama">Ollama (local, private)</option>
                    <option value="openai">OpenAI-compatible API</option>
                  </Select>
                </div>
                <div>
                  <Label htmlFor="model">Model</Label>
                  <Input id="model" value={ai.model} onChange={(e) => setAi({ ...ai, model: e.target.value })} placeholder={ai.provider === "ollama" ? "llama3.1" : "gpt-4o-mini"} />
                </div>
              </div>
              {ai.provider !== "none" && (
                <>
                  <div>
                    <Label htmlFor="base" hint={ai.provider === "ollama" ? "default http://localhost:11434" : "default https://api.openai.com/v1"}>Base URL</Label>
                    <Input id="base" value={ai.base_url} onChange={(e) => setAi({ ...ai, base_url: e.target.value })} placeholder={ai.provider === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"} />
                  </div>
                  {ai.provider === "openai" && (
                    <div>
                      <Label htmlFor="key" hint={ai.api_key_set ? "a key is saved · leave blank to keep it" : "stored locally, never shown again"}>API key</Label>
                      <div className="relative">
                        <Input id="key" type={showKey ? "text" : "password"} value={key} onChange={(e) => setKey(e.target.value)} placeholder={ai.api_key_set ? "•••••••••••• (saved)" : "sk-…"} className="pr-9" autoComplete="off" />
                        <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-fg" onClick={() => setShowKey((v) => !v)} aria-label={showKey ? "Hide key" : "Show key"}>
                          {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                        </button>
                      </div>
                      {ai.api_key_set && (
                        <button className="mt-1 inline-flex items-center gap-1 text-[11px] text-bad hover:underline" onClick={async () => {
                          const r = await api.saveSettings({ ...ai, clear_api_key: true });
                          setAi(r.ai);
                          toast.ok("API key removed.");
                        }}><Trash2 className="h-3 w-3" /> Remove saved key</button>
                      )}
                    </div>
                  )}
                  <div className="flex items-start justify-between gap-4 rounded-lg border border-line bg-panel2 px-3 py-2.5">
                    <div>
                      <div className="text-[12.5px] font-medium">Allow sending analysis text to an external API</div>
                      <div className="mt-0.5 text-[11.5px] leading-relaxed text-muted">
                        Off by default. When off, a cloud provider is refused and only a local server (Ollama) is used.
                        Only summaries and figures are sent, never your rows.
                      </div>
                    </div>
                    <Switch checked={ai.allow_external} onChange={(v) => setAi({ ...ai, allow_external: v })} label="Allow external AI" />
                  </div>
                </>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" onClick={save} loading={saving}><Save className="h-4 w-4" /> Save</Button>
                <Button variant="secondary" onClick={runTest} loading={testing} disabled={ai.provider === "none"}><Plug className="h-4 w-4" /> Test connection</Button>
                {ai.api_key_set && <Badge tone="ok"><Check className="h-2.5 w-2.5" /> key saved</Badge>}
              </div>
              {test && <Alert tone={test.ok ? "ok" : "warn"} title={test.ok ? "Connected" : "Not connected"}>{test.message}</Alert>}
            </>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title={<span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-ok" /> Privacy</span>} />
        <CardBody className="space-y-2 text-[12.5px] leading-relaxed text-muted">
          <div className="flex items-start gap-2"><Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /><span>Your files are processed on this machine. Uploads, analyses and reports live in the app's data folder and are never sent anywhere.</span></div>
          <div className="flex items-start gap-2"><Cpu className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /><span>No macros are executed, formulas in your file are read but never run as code, and the original upload is stored read-only.</span></div>
          {config && <div className="flex items-start gap-2"><Bot className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" /><span>Limits: {config.max_upload_mb} MB per file, {config.max_rows.toLocaleString()} rows per sheet. Files are kept until you delete them.</span></div>}
          {config?.privacy && <p className="border-t border-line pt-2 text-[11.5px]">{config.privacy}</p>}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="About" sub={config ? `Excel Intelligence ${config.version}` : ""} />
        <CardBody className="text-[12px] text-muted">
          React + FastAPI + DuckDB + scikit-learn. Excel reports are written with XlsxWriter formulas. Optional AI through Ollama or any
          OpenAI-compatible endpoint. Built to run offline; the desktop build bundles the backend so nothing has to be installed.
        </CardBody>
      </Card>
    </div>
  );
}
