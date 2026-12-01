import React from "react";

interface IconProps {
  className?: string;
}

/** 1. Planes: Dark square badge with white plus */
export const PlanesIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <path d="M12 7V17M7 12H17" stroke="#F1F5F9" strokeWidth="2.4" strokeLinecap="round" />
  </svg>
);

/** 2. Wires: Dark square badge with curved red trace bend */
export const WiresIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <path d="M6 7V13C6 15.5 7.5 17 10 17H18" stroke="#EF4444" strokeWidth="2.5" strokeLinecap="round" />
  </svg>
);

/** 3. Vias: Dark square badge with golden donut ring */
export const ViasIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <circle cx="12" cy="12" r="5.5" fill="#FACC15" />
    <circle cx="12" cy="12" r="2.2" fill="#1C212D" />
  </svg>
);

/** 4. Pins: Dark square badge with red rectangular SMD pad and circular pad */
export const PinsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <rect x="5.5" y="7" width="5" height="10" rx="1" fill="#EF4444" />
    <circle cx="16" cy="12" r="3.5" fill="#EF4444" />
    <circle cx="16" cy="12" r="1.5" fill="#1C212D" />
  </svg>
);

/** 5. Outlines: Dark square badge with IC outline and side leads */
export const OutlinesIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <rect x="7.5" y="7" width="9" height="10" rx="1.5" stroke="#F1F5F9" strokeWidth="1.8" />
    <path d="M4 12H7.5M16.5 12H20" stroke="#F1F5F9" strokeWidth="1.8" strokeLinecap="round" />
  </svg>
);

/** 6. Titles: Dark square badge with bold U1 text */
export const TitlesIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <text x="12" y="16.5" fill="#F1F5F9" fontSize="11" fontWeight="800" fontFamily="system-ui, -apple-system, sans-serif" textAnchor="middle" letterSpacing="-0.5px">U1</text>
  </svg>
);

/** 7. Keepouts: Dark square badge with white diagonal hatching */
export const KeepoutsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <g stroke="#F1F5F9" strokeWidth="1.6" strokeLinecap="round">
      <line x1="5.5" y1="18.5" x2="18.5" y2="5.5" />
      <line x1="5.5" y1="13.5" x2="13.5" y2="5.5" />
      <line x1="10.5" y1="18.5" x2="18.5" y2="10.5" />
      <line x1="5.5" y1="8.5" x2="8.5" y2="5.5" />
      <line x1="15.5" y1="18.5" x2="18.5" y2="15.5" />
    </g>
  </svg>
);

/** 8. Wire Keepouts: Dark square badge with red accent and prohibited wire */
export const WireKeepoutsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" stroke="#EF4444" strokeWidth="1.2" />
    <path d="M6 18L18 6" stroke="#F1F5F9" strokeWidth="2.2" strokeLinecap="round" />
    <path d="M7 11.5L11.5 7M12.5 17L17 12.5" stroke="#EF4444" strokeWidth="1.8" strokeLinecap="round" />
  </svg>
);

/** 9. Via Keepouts: Dark square badge with blue accent and target ring */
export const ViaKeepoutsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" stroke="#3B82F6" strokeWidth="1.2" />
    <circle cx="12" cy="12" r="4.2" stroke="#F1F5F9" strokeWidth="1.8" />
    <path d="M6 6L8.5 8.5M18 6L15.5 8.5M6 18L8.5 15.5M18 18L15.5 15.5" stroke="#3B82F6" strokeWidth="1.8" strokeLinecap="round" />
  </svg>
);

/** 10. Placement Keepouts: Dark square badge with dashed border and chip outline */
export const PlacementKeepoutsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <rect x="4.5" y="4.5" width="15" height="15" rx="3" stroke="#F1F5F9" strokeWidth="1.5" strokeDasharray="3 2" />
    <rect x="9" y="9" width="6" height="6" rx="1.2" fill="#F1F5F9" />
  </svg>
);

/** 11. Clearance: Dark square badge with horizontal stadium/capsule shape */
export const ClearanceIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <rect x="4.5" y="8" width="15" height="8" rx="4" stroke="#F1F5F9" strokeWidth="2" fill="none" />
  </svg>
);

/** 12. Decoupling: Dark square badge with staggered red and white blocks */
export const DecouplingIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <rect x="6" y="6" width="5.5" height="7" rx="1" fill="#EF4444" />
    <rect x="12.5" y="11" width="5.5" height="7" rx="1" fill="#F1F5F9" />
  </svg>
);

/** 13. Differential Pairs: Dark square badge with two parallel red wavy traces */
export const DiffPairsIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <path d="M5 10C8 10 9 7.5 12 7.5C15 7.5 16 10 19 10" stroke="#EF4444" strokeWidth="2.2" strokeLinecap="round" />
    <path d="M5 16C8 16 9 13.5 12 13.5C15 13.5 16 16 19 16" stroke="#EF4444" strokeWidth="2.2" strokeLinecap="round" />
  </svg>
);

/** 14. Ratlines: Dark square badge with two red square pads and dashed connecting airwire */
export const RatlinesIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <line x1="7" y1="17" x2="17" y2="7" stroke="#F1F5F9" strokeWidth="1.5" strokeDasharray="2 2" />
    <rect x="5.5" y="15.5" width="3.5" height="3.5" rx="0.8" fill="#EF4444" />
    <rect x="15" y="5" width="3.5" height="3.5" rx="0.8" fill="#EF4444" />
  </svg>
);

/** 15. Rulers: Dark square badge with white L-shaped ruler with tick marks */
export const RulersIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <path d="M6 5.5V18.5H18.5" stroke="#F1F5F9" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    <line x1="6" y1="9" x2="9.5" y2="9" stroke="#F1F5F9" strokeWidth="1.5" strokeLinecap="round" />
    <line x1="6" y1="13" x2="9.5" y2="13" stroke="#F1F5F9" strokeWidth="1.5" strokeLinecap="round" />
    <line x1="10" y1="15" x2="10" y2="18.5" stroke="#F1F5F9" strokeWidth="1.5" strokeLinecap="round" />
    <line x1="14" y1="15" x2="14" y2="18.5" stroke="#F1F5F9" strokeWidth="1.5" strokeLinecap="round" />
  </svg>
);

/** 16. Background Grid: Dark square badge with 3x3 white dot matrix */
export const BackgroundGridIcon: React.FC<IconProps> = ({ className = "w-5 h-5" }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect width="24" height="24" rx="5" fill="#1C212D" />
    <circle cx="8" cy="8" r="1.3" fill="#F1F5F9" />
    <circle cx="12" cy="8" r="1.3" fill="#F1F5F9" />
    <circle cx="16" cy="8" r="1.3" fill="#F1F5F9" />
    <circle cx="8" cy="12" r="1.3" fill="#F1F5F9" />
    <circle cx="12" cy="12" r="1.3" fill="#F1F5F9" />
    <circle cx="16" cy="12" r="1.3" fill="#F1F5F9" />
    <circle cx="8" cy="16" r="1.3" fill="#F1F5F9" />
    <circle cx="12" cy="16" r="1.3" fill="#F1F5F9" />
    <circle cx="16" cy="16" r="1.3" fill="#F1F5F9" />
  </svg>
);
