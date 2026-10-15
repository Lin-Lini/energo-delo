/** Собственный знак ЭнергоДела. Та же геометрия используется в favicon.svg. */
export default function BrandMark({
  size = 40,
  monochrome = false,
}: {
  size?: number;
  monochrome?: boolean;
}) {
  return (
    <svg
      className="brand-symbol"
      width={size}
      height={size}
      viewBox="0 0 40 40"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M8 4H35V13H20L11 24H4V8C4 5.79 5.79 4 8 4ZM29 16H36V32C36 34.21 34.21 36 32 36H5V27H20L29 16Z"
        fill="currentColor"
      />
      <path
        d="M26 4H35V13L26 4Z"
        fill={monochrome ? "currentColor" : "var(--brand-facet)"}
      />
    </svg>
  );
}
