import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

const base = (size: number) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
});

export const IconSparkle = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
    <path d="M18.5 16.5l.7 1.9 1.9.7-1.9.7-.7 1.9-.7-1.9-1.9-.7 1.9-.7.7-1.9z" />
  </svg>
);

export const IconChat = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M21 12a8 8 0 0 1-8 8H8l-4 3v-6.5A8 8 0 0 1 13 4a8 8 0 0 1 8 8z" />
  </svg>
);

export const IconCompass = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M15.5 8.5l-2 5-5 2 2-5 5-2z" />
  </svg>
);

export const IconBag = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M6 7h12l1 13H5L6 7z" />
    <path d="M9 7V5.5a3 3 0 0 1 6 0V7" />
  </svg>
);

export const IconReceipt = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M5 3h14v18l-2.5-1.6L14 21l-2-1.6L10 21l-2.5-1.6L5 21V3z" />
    <path d="M9 8h6M9 12h6" />
  </svg>
);

export const IconUser = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <circle cx="12" cy="8" r="3.6" />
    <path d="M4.5 20a7.5 7.5 0 0 1 15 0" />
  </svg>
);

export const IconPlus = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export const IconMinus = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M5 12h14" />
  </svg>
);

export const IconTrash = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13" />
  </svg>
);

export const IconCheck = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M4.5 12.5l5 5 10-11" />
  </svg>
);

export const IconX = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);

export const IconClock = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7.5V12l3 2" />
  </svg>
);

export const IconStar = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} fill="currentColor" stroke="none" {...p}>
    <path d="M12 3.6l2.5 5.3 5.6.7-4.1 4 1 5.6-5-2.8-5 2.8 1-5.6-4.1-4 5.6-.7L12 3.6z" />
  </svg>
);

export const IconLeaf = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M20 4c0 9-5 13-11 13H5c0-8 5-13 11-13h4z" />
    <path d="M5 20c2-5 5-8 10-10" />
  </svg>
);

export const IconFlame = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 3c3 4 5 5.6 5 9a5 5 0 0 1-10 0c0-1.6.6-2.6 1.6-3.8.4 1.4 1.1 2.2 2.1 2.6C11 8.7 11 5.7 12 3z" />
  </svg>
);

export const IconSend = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M4 12l16-7-6.2 16-2.4-6.2L4 12z" />
  </svg>
);

export const IconLogout = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M14 4H6v16h8" />
    <path d="M17 8l4 4-4 4M21 12H10" />
  </svg>
);

export const IconAlert = ({ size = 15, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 4l9 16H3L12 4z" />
    <path d="M12 10v4M12 17h.01" />
  </svg>
);

export const IconTool = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M14.5 3.5a4.5 4.5 0 0 0-5.6 5.6L3.5 14.5l3 3 5.4-5.4a4.5 4.5 0 0 0 5.6-5.6l-2.4 2.4-2.5-.6-.6-2.5 2.4-2.3z" />
  </svg>
);

export const IconChevron = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M9 6l6 6-6 6" />
  </svg>
);

export const IconArrow = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const IconShield = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 3l7 3v6c0 4.2-2.9 7.6-7 9-4.1-1.4-7-4.8-7-9V6l7-3z" />
    <path d="M9 12l2 2 4-4" />
  </svg>
);

export const IconPin = ({ size = 14, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M12 21s6.5-6 6.5-11a6.5 6.5 0 1 0-13 0C5.5 15 12 21 12 21z" />
    <circle cx="12" cy="10" r="2.4" />
  </svg>
);

export const IconRefresh = ({ size = 15, ...p }: IconProps) => (
  <svg {...base(size)} {...p}>
    <path d="M20 12a8 8 0 1 1-2.6-5.9" />
    <path d="M20 4v4.5h-4.5" />
  </svg>
);

/** Twiggy mark: a stylised twig with two leaves. */
export const TwiggyMark = ({ size = 34 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 40 40" fill="none">
    <defs>
      <linearGradient id="twig-a" x1="6" y1="34" x2="34" y2="6">
        <stop stopColor="#F5B35A" />
        <stop offset="1" stopColor="#4ADE9B" />
      </linearGradient>
    </defs>
    <rect x="0.8" y="0.8" width="38.4" height="38.4" rx="11" stroke="url(#twig-a)" strokeOpacity="0.45" strokeWidth="1.2" />
    <path d="M11 29c0-9 6.5-15 15-15" stroke="url(#twig-a)" strokeWidth="2.1" strokeLinecap="round" />
    <path d="M19.5 15.5c1.6-3.4 4.6-5.2 8-5.2.3 3.6-1.6 6.6-5.1 7.9-1.3.5-2.4.4-3.1-.3" fill="#F5B35A" fillOpacity="0.22" stroke="url(#twig-a)" strokeWidth="1.3" strokeLinejoin="round" />
    <path d="M13.6 23.4c-3.4.4-6.1-1-7.4-3.6 2.9-1.8 6.1-1.2 8.2 1.3.6.8.6 1.7-.1 2.2" fill="#4ADE9B" fillOpacity="0.2" stroke="url(#twig-a)" strokeWidth="1.3" strokeLinejoin="round" />
  </svg>
);
