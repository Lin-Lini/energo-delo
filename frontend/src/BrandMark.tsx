/** Собственный знак: лист дела, корешок и три строки, образующие букву «Э». */
export default function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg viewBox="0 0 40 44" fill="none">
        <path d="M5 3h22l8 8v30H5V3Z" stroke="currentColor" strokeWidth="1.8" />
        <path d="M27 3v9h8M11 3v38" stroke="currentColor" strokeWidth="1.4" />
        <path
          d="M17 17h7c4 0 6 2 6 6s-2 6-6 6h-7m1-6h12"
          stroke="currentColor"
          strokeWidth="2"
        />
        <path className="brand-mark-tab" d="M2 32h9v4H2z" fill="currentColor" />
      </svg>
    </span>
  );
}
