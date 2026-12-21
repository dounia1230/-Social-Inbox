"use client";
// Small presentational components. React escapes every value it renders, so
// customer text can never inject HTML here.

import type { Channel, RiskLevel } from "@/lib/api";
import { CHANNEL, RISK } from "@/lib/format";

export const RiskPill = ({ level }: { level: RiskLevel }) => (
  <span className={`pill ${level}`}>
    <span className="dot" />
    {RISK[level] ?? level}
  </span>
);

export const ChannelBadge = ({ channel }: { channel: Channel }) => (
  <span className={`chan ${channel}`}>{CHANNEL[channel] ?? channel}</span>
);

export const Spinner = () => <span className="spinner" aria-label="Chargement" />;

export const Loading = () => (
  <div className="empty">
    <Spinner />
  </div>
);

export function Kpi({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="card kpi">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {hint != null && <div className="hint">{hint}</div>}
    </div>
  );
}

export function HBar({ label, value, tone = "" }: { label: string; value: number; tone?: string }) {
  return (
    <div className="hbar">
      <span className="small">{label}</span>
      <div className="track">
        <span className={tone} style={{ width: `${Math.min(100, value)}%` }} />
      </div>
      <span className="small">{value} %</span>
    </div>
  );
}

export function Bars({ data }: { data: { label: string; value: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <div className="bars">
      {data.map((d) => (
        <div className="bar" key={d.label} title={`${d.value}`}>
          <small>{d.value || ""}</small>
          <span className="v" style={{ height: `${(d.value / max) * 100}%` }} />
          <small>{d.label}</small>
        </div>
      ))}
    </div>
  );
}

export function Toggle({ checked, disabled, onChange }: { checked: boolean; disabled?: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span />
    </label>
  );
}

export function Meter({ value }: { value: number }) {
  return (
    <div className="meter">
      <span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}
