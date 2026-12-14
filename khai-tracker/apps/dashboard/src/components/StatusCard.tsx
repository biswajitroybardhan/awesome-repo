interface StatusCardProps {
  title: string;
  value: string;
  hint?: string;
}

export function StatusCard({ title, value, hint }: StatusCardProps) {
  return (
    <section className="status-card">
      <h2>{title}</h2>
      <p className="status-card__value">{value}</p>
      {hint ? <p className="status-card__hint">{hint}</p> : null}
    </section>
  );
}
