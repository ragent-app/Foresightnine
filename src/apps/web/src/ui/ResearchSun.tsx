import { useEffect, useId, useRef } from "react";

/** The same silhouette as /f9.svg, with independently moving reflections. */
export function ResearchSun({ welcome = false }: { welcome?: boolean }) {
  const sun = useRef<SVGSVGElement>(null);
  useEffect(() => {
    const node = sun.current;
    if (!node) return;
    let inView = true;
    const pause = () => node.toggleAttribute("data-paused", document.hidden || !inView);
    const observer = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([entry]) => {
      inView = !!entry?.isIntersecting;
      pause();
    });
    observer?.observe(node);
    document.addEventListener("visibilitychange", pause);
    pause();
    return () => { observer?.disconnect(); document.removeEventListener("visibilitychange", pause); };
  }, []);
  const amber = useId();
  const disc = `${amber}-disc`;
  return (
    <svg ref={sun} className={welcome ? "research-sun sun" : "research-sun"} viewBox="0 0 100 100" aria-hidden="true">
      <defs>
        <linearGradient id={amber} gradientUnits="userSpaceOnUse" x2="35" y2="100">
          <stop stopColor="#ffbf31" /><stop offset="1" stopColor="#ffa317" />
        </linearGradient>
        <clipPath id={disc}><circle cx="50" cy="50" r="50" /></clipPath>
      </defs>
      <g fill={`url(#${amber})`}>
        <path clipPath={`url(#${disc})`} d="M0 0h100v45H0z" />
        {[49, 59, 69, 79, 89, 98].map((y, i) => (
          <rect key={y} clipPath={`url(#${disc})`} y={y} width="100" height={Math.max(2, 6 - i)}
            style={{ animationDelay: `${(i - 5) * 260}ms` }} />
        ))}
      </g>
    </svg>
  );
}
