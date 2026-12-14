import { useEffect, useState } from "react";

import { fetchHealth, type HealthResponse } from "../api/client";
import { StatusCard } from "../components/StatusCard";

export function Dashboard() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    fetchHealth(controller.signal)
      .then(setHealth)
      .catch((cause: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(cause instanceof Error ? cause.message : "Unknown error");
      });

    return () => controller.abort();
  }, []);

  const apiValue = health ? "Online" : error ? "Unreachable" : "Checking…";
  const apiHint = health
    ? `${health.service} (${health.environment})`
    : (error ?? "Waiting for the API");

  return (
    <main className="dashboard">
      <header className="dashboard__header">
        <p className="dashboard__eyebrow">Khai Tracker</p>
        <h1>Clinic dashboard</h1>
        <p className="dashboard__subtitle">
          Scaffold dashboard. Wire real clinic metrics and auth before use.
        </p>
      </header>

      <div className="dashboard__grid">
        <StatusCard title="API" value={apiValue} hint={apiHint} />
        <StatusCard title="Patients" value="—" hint="Not wired yet" />
        <StatusCard title="Review queue" value="—" hint="Not wired yet" />
      </div>
    </main>
  );
}
