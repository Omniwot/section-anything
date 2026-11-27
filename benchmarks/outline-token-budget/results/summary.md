# Results: section-anything 0.1.12, Free mode, cl100k_base tokens

| Document | Type | Pages | Sections | Free s | Full text tok | Outline tok (compact / MCP outline_pdf / CLI / MCP section_pdf JSON) | Median section tok | Largest section tok | Full / (outline + median) | Full / (outline + largest) |
|---|---|---|---|---|---|---|---|---|---|---|
| docbench-0 | academia | 10 | 17 | 1.32 | 10,600 | 303 / 370 / 206 / 2,577 | 323 | 1,634 | 16.9x | 5.5x |
| docbench-1 | academia | 11 | 14 | 0.42 | 9,622 | 224 / 285 / 139 / 1,956 | 239 | 3,175 | 20.8x | 2.8x |
| docbench-5 | academia | 14 | 18 | 0.6 | 13,689 | 289 / 358 / 181 / 2,515 | 534 | 3,748 | 16.6x | 3.4x |
| docbench-12 | academia | 7 | 13 | 0.39 | 6,772 | 201 / 260 / 126 / 1,849 | 424 | 1,477 | 10.8x | 4.0x |
| docbench-50 | finance | 100 | 239 | 3.13 | 89,968 | 3,838 / 4,349 / 2,483 / 31,179 | 167 | 2,887 | 22.5x | 13.4x |
| docbench-60 | finance | 148 | 246 | 7.28 | 106,635 | 3,854 / 4,428 / 2,433 / 32,666 | 127 | 7,373 | 26.8x | 9.5x |
| docbench-90 | government | 23 | 11 | 1.02 | 8,494 | 255 / 310 / 181 / 1,909 | 482 | 1,938 | 11.5x | 3.9x |
| docbench-100 | government | 18 | 74 | 0.77 | 7,085 | 1,682 / 1,896 / 1,298 / 12,035 | 27 | 561 | 4.1x | 3.2x |
| docbench-140 | legal | 17 | 17 | 0.62 | 6,980 | 170 / 237 / 65 / 2,182 | 296 | 1,461 | 15.0x | 4.3x |
| docbench-150 | legal | 64 | 66 | 2.36 | 32,891 | 1,021 / 1,186 / 620 / 8,897 | 376 | 2,966 | 23.5x | 8.2x |
| longdocurl-4071554 | conference programme | 51 | 451 | 0.94 | 18,505 | 11,185 / 12,120 / 8,865 / 65,980 | 15 | 321 | 1.7x | 1.6x |
| longdocurl-4053330 | instruction manual | 65 | 112 | 1.15 | 18,271 | 1,551 / 1,896 / 962 / 18,040 | 116 | 1,060 | 11.0x | 7.0x |
| longdocurl-4080988 | research report | 69 | 37 | 1.67 | 30,421 | 519 / 631 / 290 / 5,290 | 355 | 7,161 | 34.8x | 4.0x |
| longdocurl-4077673 | report | 74 | 92 | 2.36 | 38,222 | 1,742 / 2,003 / 1,222 / 17,375 | 185 | 1,079 | 19.8x | 13.5x |
| longdocurl-4120427 | education paper | 79 | 32 | 1.44 | 32,058 | 675 / 777 / 452 / 4,956 | 699 | 2,742 | 23.3x | 9.4x |
| longdocurl-4016916 | legislation | 90 | 22 | 1.56 | 36,963 | 446 / 523 / 294 / 3,590 | 597 | 4,854 | 35.4x | 7.0x |
| longdocurl-4174854 | technical manual | 98 | 194 | 2.67 | 47,283 | 2,630 / 3,133 / 1,513 / 28,173 | 148 | 1,081 | 17.0x | 12.7x |
| longdocurl-4181009 | statistics listing (no ToUnicode fonts) | 112 | 0 | 3.93 | 577,324 | 0 / 27 / 0 / 5,212 | - | - | - | - |
| longdocurl-4010333 | manual | 123 | 5 | 3.69 | 66,873 | 82 / 125 / 47 / 798 | 9,074 | 25,741 | 7.3x | 2.6x |
| longdocurl-4046780 | international report | 129 | 235 | 15.56 | 114,306 | 4,770 / 5,286 / 3,412 / 34,442 | 116 | 3,699 | 23.4x | 13.5x |
| longdocurl-4003168 | research report | 147 | 134 | 2.4 | 59,913 | 1,999 / 2,330 / 1,177 / 19,608 | 190 | 6,031 | 27.4x | 7.5x |

Documents run: 21 of 21. Documents with an outline (at least one section): 20.
Medians (min, max) over the documents with an outline:

| Quantity | Median | Min | Max |
|---|---|---|---|
| pages | 67.0 | 7 | 148 |
| sections | 51.5 | 5 | 451 |
| seconds_wall | 1.5 | 0.39 | 15.56 |
| full_text_tokens | 31239.5 | 6772 | 114306 |
| full_markdown_tokens | 27562.0 | 5673 | 87766 |
| outline_compact_tokens | 848.0 | 82 | 11185 |
| outline_mcp_tokens | 981.5 | 125 | 12120 |
| outline_cli_tokens | 536.0 | 47 | 8865 |
| outline_mcp_json_tokens | 7093.5 | 798 | 65980 |
| outline_pct_of_full | 3.05 | 0.1 | 60.4 |
| section_median_tokens | 267.5 | 15 | 9074 |
| section_median_nonempty_tokens | 331.5 | 15 | 9074 |
| section_max_tokens | 2814.5 | 321 | 25741 |
| ratio_median | 18.4 | 1.7 | 35.4 |
| ratio_largest | 6.25 | 1.6 | 13.5 |
| ratio_mcp_outline_median | 16.4 | 1.5 | 33.0 |
| ratio_mcp_json_median | 3.3 | 0.3 | 8.8 |

ratio_median >= 10x: 17 of 20
outline_compact_tokens <= 1,000: 10 of 20; <= 2,000: 15 of 20
documents with 5 sections or fewer: longdocurl-4181009 (0), longdocurl-4010333 (5)
