export interface PageTitleProps {
  title: string;
  /** One short sentence saying what the page is for. */
  description: string;
}

/** The fixed heading of a page, with a line under it, as on Pipelines. */
export function PageTitle({ title, description }: PageTitleProps) {
  return (
    <div className="flex flex-col gap-1">
      <h1 className="text-h1 font-bold tracking-[-0.6px]">{title}</h1>
      <p className="text-small text-text-2">{description}</p>
    </div>
  );
}
