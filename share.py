"""Public share preview page for a single story — headline + partial body,
then a straight-to-source "Read full story" button (no gate, no app
required), with a quiet "open Elara" hook underneath. See main.py's
GET /s/{story_id} route, which just fetches the row and hands it here.

No image generation yet (og:image) — that needs Pillow + bundled font
files, deferred until this text page itself is confirmed. Prototyped and
approved as an artifact first: https://claude.ai/code/artifact/5097b438-a548-48e9-9bf4-8fc57c6569fe
"""
from __future__ import annotations
import html
import os
from urllib.parse import urlparse

# Extracted from prototype/index.html's WORDMARK_SVG — that constant also
# includes a stroke-dasharray "draw-in" reveal animation (for the drawer
# opening), which this static context doesn't need; this is just the
# finished filled letterform path, recolored via fill="currentColor" so
# the surrounding CSS controls its color.
_WORDMARK_VIEWBOX = "463.766 251.140 516.932 174.520"
_WORDMARK_PATH_D = "M 468.14,367.75 C 469.62 368.81, 471.36 369.17, 474.61 368.64 C 477.86 368.11, 479.95 366.94, 484.41 365.11 C 488.87 363.28, 491.85 362.06, 496.91 359.48 C 501.98 356.90, 504.77 355.23, 509.73 352.21 C 514.68 349.18, 517.31 347.43, 521.70 344.34 C 526.09 341.25, 528.26 339.69, 531.67 336.76 C 535.09 333.84, 537.21 332.74, 538.78 329.71 C 540.35 326.68, 540.40 324.49, 539.54 321.63 C 538.68 318.78, 537.37 316.70, 534.46 315.45 C 531.54 314.21, 529.13 314.22, 524.97 315.41 C 520.80 316.60, 518.45 318.10, 513.64 321.41 C 508.84 324.71, 506.00 326.96, 500.95 331.95 C 495.89 336.93, 492.95 340.12, 488.36 346.33 C 483.77 352.53, 481.34 356.24, 477.99 362.98 C 474.64 369.72, 473.13 373.48, 471.61 380.02 C 470.10 386.55, 469.73 389.98, 470.42 395.65 C 471.11 401.32, 472.06 404.24, 475.05 408.38 C 478.05 412.52, 480.43 414.42, 485.41 416.36 C 490.38 418.30, 493.60 418.57, 499.95 418.08 C 506.30 417.59, 509.92 416.61, 517.15 413.90 C 524.37 411.19, 528.25 409.25, 536.08 404.53 C 543.90 399.81, 548.16 396.79, 556.29 390.30 C 564.42 383.80, 568.80 379.86, 576.72 372.07 C 584.63 364.27, 588.61 359.80, 595.87 351.31 C 603.13 342.82, 606.77 338.16, 613.03 329.63 C 619.30 321.10, 622.33 316.57, 627.20 308.65 C 632.07 300.74, 634.10 296.77, 637.38 290.05 C 640.66 283.32, 641.91 280.29, 643.61 275.02 C 645.30 269.75, 646.28 267.52, 645.84 263.70 C 645.40 259.88, 644.14 257.72, 641.41 255.93 C 638.68 254.14, 636.12 253.59, 632.18 254.75 C 628.25 255.91, 626.35 257.72, 621.75 261.72 C 617.15 265.71, 614.61 268.38, 609.19 274.74 C 603.77 281.09, 600.52 285.14, 594.66 293.49 C 588.80 301.84, 585.47 306.91, 579.88 316.47 C 574.30 326.03, 571.33 331.47, 566.74 341.29 C 562.14 351.11, 559.89 356.41, 556.89 365.56 C 553.89 374.71, 552.73 379.30, 551.73 387.03 C 550.74 394.77, 550.60 398.36, 551.91 404.24 C 553.22 410.12, 554.57 412.87, 558.29 416.45 C 562.00 420.03, 564.92 421.16, 570.48 422.13 C 576.05 423.11, 579.39 422.67, 586.13 421.32 C 592.88 419.98, 596.74 418.52, 604.20 415.40 C 611.66 412.29, 615.78 410.01, 623.44 405.77 C 631.09 401.52, 635.21 398.85, 642.47 394.18 C 649.74 389.52, 653.52 386.83, 659.78 382.44 C 666.04 378.05, 669.00 375.76, 673.79 372.24 C 678.58 368.71, 680.96 367.53, 683.74 364.81 C 686.51 362.08, 687.36 360.90, 687.66 358.62 C 687.96 356.34, 687.04 354.93, 685.24 353.41 C 683.44 351.88, 681.55 350.81, 678.65 350.98 C 675.76 351.16, 673.98 352.25, 670.78 354.27 C 667.58 356.29, 666.03 358.03, 662.66 361.10 C 659.30 364.16, 657.38 365.90, 653.97 369.60 C 650.55 373.29, 648.67 375.45, 645.58 379.56 C 642.48 383.66, 640.91 385.98, 638.51 390.14 C 636.10 394.30, 634.82 396.42, 633.54 400.35 C 632.26 404.27, 631.57 406.38, 632.08 409.76 C 632.60 413.15, 633.77 414.98, 636.13 417.26 C 638.49 419.54, 640.42 420.82, 643.90 421.17 C 647.38 421.52, 649.58 420.69, 653.54 419.01 C 657.51 417.32, 659.55 415.79, 663.72 412.76 C 667.88 409.72, 670.11 407.76, 674.38 403.84 C 678.65 399.93, 680.99 397.56, 685.05 393.18 C 689.11 388.80, 691.21 386.29, 694.68 381.93 C 698.15 377.56, 700.37 375.12, 702.39 371.35 C 704.40 367.58, 705.30 365.51, 704.77 363.07 C 704.25 360.63, 702.22 359.28, 699.74 359.16 C 697.26 359.04, 695.03 359.91, 692.37 362.46 C 689.71 365.01, 688.53 367.78, 686.44 371.91 C 684.35 376.05, 683.27 378.77, 681.92 383.12 C 680.57 387.47, 679.69 389.74, 679.71 393.67 C 679.72 397.60, 680.14 399.71, 682.00 402.78 C 683.85 405.84, 685.55 407.66, 688.99 408.98 C 692.43 410.31, 694.84 410.05, 699.18 409.40 C 703.52 408.75, 705.85 407.77, 710.68 405.74 C 715.51 403.72, 718.20 402.21, 723.33 399.28 C 728.46 396.34, 731.28 394.36, 736.33 391.05 C 741.39 387.74, 744.07 385.73, 748.60 382.73 C 753.12 379.74, 755.97 378.27, 758.95 376.07 C 761.93 373.87, 763.00 372.85, 763.50 371.73 C 763.99 370.62, 762.73 369.95, 761.43 370.51 C 760.13 371.07, 758.75 371.98, 756.98 374.55 C 755.21 377.11, 754.40 379.67, 752.56 383.32 C 750.72 386.98, 749.46 389.39, 747.77 392.84 C 746.08 396.28, 744.49 397.80, 744.11 400.56 C 743.74 403.33, 744.42 404.96, 745.90 406.66 C 747.38 408.37, 749.05 409.29, 751.50 409.08 C 753.95 408.87, 755.55 407.99, 758.13 405.61 C 760.71 403.23, 761.58 400.79, 764.40 397.18 C 767.21 393.57, 768.91 391.29, 772.20 387.57 C 775.49 383.85, 777.40 381.82, 780.86 378.57 C 784.32 375.32, 786.19 373.71, 789.51 371.33 C 792.83 368.96, 794.47 368.07, 797.47 366.68 C 800.48 365.29, 801.76 364.99, 804.54 364.39 C 807.32 363.79, 808.50 363.79, 811.39 363.67 C 814.28 363.55, 815.67 363.72, 818.99 363.78 C 822.31 363.85, 824.10 364.01, 827.97 364.01 C 831.83 364.00, 833.96 363.98, 838.32 363.76 C 842.67 363.54, 845.08 363.35, 849.76 362.89 C 854.44 362.43, 857.02 362.07, 861.73 361.46 C 866.44 360.86, 868.98 360.39, 873.29 359.85 C 877.59 359.32, 879.86 359.25, 883.26 358.80 C 886.65 358.34, 888.32 358.50, 890.27 357.57 C 892.22 356.64, 892.79 355.61, 893.00 354.14 C 893.21 352.67, 892.71 351.34, 891.33 350.22 C 889.95 349.10, 888.70 347.99, 886.11 348.54 C 883.53 349.09, 882.10 350.75, 878.41 352.97 C 874.72 355.20, 872.30 356.65, 867.66 359.65 C 863.03 362.65, 860.23 364.40, 855.23 367.97 C 850.23 371.54, 847.30 373.68, 842.66 377.50 C 838.03 381.32, 835.58 383.41, 832.06 387.08 C 828.54 390.76, 826.63 392.42, 825.06 395.87 C 823.48 399.33, 823.27 401.42, 824.19 404.36 C 825.12 407.30, 826.66 409.32, 829.67 410.59 C 832.67 411.87, 835.01 411.63, 839.20 410.73 C 843.40 409.82, 845.69 408.46, 850.63 406.06 C 855.58 403.66, 858.45 402.00, 863.95 398.74 C 869.46 395.48, 872.61 393.44, 878.16 389.75 C 883.71 386.06, 886.72 383.81, 891.69 380.27 C 896.66 376.73, 899.80 374.87, 903.00 372.04 C 906.20 369.21, 907.44 367.81, 907.68 366.12 C 907.93 364.42, 906.18 363.16, 904.22 363.56 C 902.25 363.96, 900.34 365.15, 897.87 368.14 C 895.40 371.14, 893.79 374.05, 891.88 378.54 C 889.98 383.03, 888.85 385.94, 888.34 390.58 C 887.83 395.22, 887.61 397.91, 889.32 401.74 C 891.04 405.57, 892.90 407.54, 896.93 409.73 C 900.95 411.92, 903.73 412.29, 909.46 412.69 C 915.20 413.10, 918.65 412.68, 925.61 411.77 C 932.57 410.85, 937.22 409.67, 944.25 408.11 C 951.29 406.56, 955.25 405.50, 960.80 404.00 C 966.35 402.50, 968.70 401.96, 971.99 400.61 C 975.28 399.25, 976.39 398.44, 977.25 397.21 C 978.11 395.98, 977.70 394.89, 976.29 394.45 C 974.87 394.01, 973.58 394.20, 970.18 395.01 C 966.77 395.83, 964.67 396.93, 959.26 398.52 C 953.84 400.12, 949.96 401.41, 943.10 402.97 C 936.24 404.53, 931.57 405.60, 924.95 406.32 C 918.33 407.03, 914.94 407.09, 910.01 406.55 C 905.08 406.01, 903.03 405.14, 900.29 403.61 C 897.55 402.08, 897.09 401.23, 896.32 398.91 C 895.55 396.59, 895.54 395.24, 896.42 392.02 C 897.31 388.80, 898.75 386.47, 900.76 382.80 C 902.77 379.14, 904.88 376.98, 906.47 373.71 C 908.06 370.44, 909.01 368.67, 908.73 366.44 C 908.44 364.22, 907.11 362.57, 905.05 362.60 C 903.00 362.62, 901.80 363.93, 898.44 366.56 C 895.08 369.20, 892.92 372.01, 888.27 375.76 C 883.63 379.50, 880.64 381.72, 875.21 385.29 C 869.77 388.87, 866.58 390.79, 861.11 393.64 C 855.64 396.49, 852.61 397.83, 847.87 399.54 C 843.13 401.25, 840.65 401.53, 837.40 402.19 C 834.15 402.86, 833.05 402.73, 831.60 402.88 C 830.16 403.04, 830.10 403.68, 830.18 402.97 C 830.25 402.27, 830.64 401.68, 831.98 399.37 C 833.32 397.06, 833.99 394.88, 836.88 391.41 C 839.77 387.94, 842.08 385.70, 846.44 382.01 C 850.79 378.32, 853.71 376.20, 858.65 372.96 C 863.58 369.73, 866.37 368.08, 871.12 365.85 C 875.86 363.63, 878.52 363.01, 882.38 361.84 C 886.25 360.67, 888.26 361.26, 890.45 360.01 C 892.63 358.76, 892.84 357.37, 893.30 355.58 C 893.76 353.78, 893.66 352.41, 892.74 351.03 C 891.82 349.66, 890.92 348.90, 888.71 348.69 C 886.50 348.49, 885.03 349.29, 881.70 350.03 C 878.37 350.77, 876.24 351.53, 872.05 352.40 C 867.87 353.27, 865.35 353.73, 860.77 354.38 C 856.19 355.03, 853.67 355.32, 849.15 355.64 C 844.62 355.96, 842.31 356.00, 838.13 355.98 C 833.95 355.95, 832.00 355.78, 828.24 355.53 C 824.48 355.28, 822.82 354.92, 819.34 354.73 C 815.85 354.54, 814.22 354.30, 810.82 354.57 C 807.42 354.85, 805.71 355.06, 802.33 356.10 C 798.95 357.13, 797.33 357.85, 793.92 359.75 C 790.50 361.66, 788.79 362.87, 785.24 365.63 C 781.69 368.38, 779.84 370.16, 776.18 373.53 C 772.51 376.91, 770.60 378.99, 766.93 382.50 C 763.26 386.02, 761.18 388.05, 757.83 391.11 C 754.47 394.17, 752.26 395.41, 750.16 397.80 C 748.06 400.19, 747.53 401.44, 747.33 403.07 C 747.13 404.70, 748.01 405.69, 749.16 405.94 C 750.32 406.19, 751.62 406.03, 753.11 404.32 C 754.60 402.61, 754.89 400.62, 756.63 397.40 C 758.37 394.18, 759.79 391.88, 761.82 388.23 C 763.85 384.58, 765.73 382.55, 766.76 379.15 C 767.79 375.74, 767.90 373.66, 766.98 371.21 C 766.05 368.75, 764.60 367.17, 762.14 366.88 C 759.68 366.60, 758.09 367.61, 754.66 369.77 C 751.23 371.93, 749.30 374.39, 745.00 377.67 C 740.69 380.95, 738.07 382.94, 733.14 386.17 C 728.21 389.40, 725.35 391.24, 720.35 393.81 C 715.36 396.38, 712.60 397.58, 708.17 399.02 C 703.73 400.46, 701.41 400.77, 698.18 401.02 C 694.95 401.27, 693.82 400.78, 692.01 400.29 C 690.20 399.79, 689.86 399.81, 689.15 398.55 C 688.45 397.28, 688.28 396.46, 688.50 393.95 C 688.72 391.44, 688.92 389.43, 690.25 385.99 C 691.59 382.55, 693.10 380.18, 695.19 376.75 C 697.28 373.31, 699.33 371.55, 700.70 368.83 C 702.07 366.11, 702.31 364.54, 702.03 363.15 C 701.76 361.76, 700.59 360.98, 699.33 361.87 C 698.07 362.77, 697.65 364.35, 695.73 367.62 C 693.80 370.89, 692.69 373.90, 689.69 378.21 C 686.69 382.52, 684.62 384.99, 680.73 389.16 C 676.83 393.33, 674.43 395.58, 670.21 399.07 C 666.00 402.55, 663.62 404.26, 659.65 406.58 C 655.69 408.89, 653.48 409.66, 650.38 410.64 C 647.29 411.62, 646.01 411.30, 644.19 411.49 C 642.38 411.68, 642.02 412.11, 641.32 411.59 C 640.63 411.06, 640.72 410.65, 640.70 408.86 C 640.68 407.08, 640.41 405.71, 641.22 402.65 C 642.03 399.60, 642.79 397.37, 644.76 393.58 C 646.73 389.80, 648.19 387.49, 651.07 383.72 C 653.95 379.95, 655.80 377.90, 659.16 374.72 C 662.52 371.55, 664.49 370.01, 667.88 367.86 C 671.28 365.71, 673.32 365.27, 676.13 363.98 C 678.93 362.70, 680.33 362.67, 681.92 361.44 C 683.52 360.21, 683.84 358.83, 684.09 357.83 C 684.34 356.84, 684.16 356.03, 683.16 356.46 C 682.15 356.89, 681.58 357.62, 679.08 360.00 C 676.59 362.38, 675.02 364.54, 670.67 368.35 C 666.32 372.16, 663.39 374.54, 657.33 379.05 C 651.27 383.56, 647.52 386.25, 640.35 390.89 C 633.19 395.53, 629.08 398.17, 621.51 402.25 C 613.95 406.33, 609.81 408.47, 602.55 411.32 C 595.28 414.16, 591.45 415.33, 585.21 416.45 C 578.97 417.58, 576.05 417.67, 571.35 416.93 C 566.66 416.19, 564.77 415.50, 561.74 412.76 C 558.72 410.02, 557.47 408.29, 556.21 403.23 C 554.95 398.17, 554.69 394.80, 555.45 387.47 C 556.21 380.13, 557.20 375.54, 560.01 366.57 C 562.83 357.59, 565.02 352.29, 569.54 342.60 C 574.07 332.91, 577.03 327.50, 582.64 318.10 C 588.25 308.70, 591.62 303.68, 597.61 295.62 C 603.59 287.55, 606.99 283.62, 612.56 277.78 C 618.14 271.94, 621.08 269.60, 625.50 266.42 C 629.91 263.23, 632.08 262.94, 634.63 261.86 C 637.19 260.78, 637.31 260.55, 638.25 261.03 C 639.20 261.51, 639.23 261.73, 639.34 264.27 C 639.45 266.80, 639.92 268.86, 638.81 273.69 C 637.71 278.52, 636.73 281.76, 633.83 288.41 C 630.94 295.06, 629.00 299.05, 624.35 306.94 C 619.70 314.83, 616.73 319.36, 610.58 327.85 C 604.44 336.34, 600.83 340.98, 593.63 349.39 C 586.43 357.80, 582.46 362.22, 574.58 369.88 C 566.70 377.54, 562.32 381.41, 554.23 387.68 C 546.15 393.96, 541.87 396.85, 534.15 401.25 C 526.43 405.65, 522.55 407.35, 515.64 409.67 C 508.73 412.00, 505.25 412.59, 499.61 412.87 C 493.98 413.15, 491.47 412.63, 487.46 411.07 C 483.46 409.51, 481.97 408.28, 479.59 405.07 C 477.21 401.85, 476.24 399.78, 475.57 394.98 C 474.90 390.18, 474.94 387.05, 476.24 381.06 C 477.54 375.06, 478.88 371.38, 482.06 365.00 C 485.23 358.62, 487.60 354.99, 492.11 349.17 C 496.62 343.34, 499.60 340.27, 504.61 335.88 C 509.62 331.48, 512.63 329.58, 517.17 327.18 C 521.71 324.78, 524.21 324.67, 527.29 323.88 C 530.36 323.08, 531.30 323.43, 532.56 323.21 C 533.82 322.99, 533.84 322.38, 533.60 322.76 C 533.35 323.15, 532.68 323.37, 531.31 325.13 C 529.95 326.90, 529.43 328.76, 526.77 331.60 C 524.11 334.43, 522.07 336.24, 518.03 339.31 C 513.99 342.38, 511.39 344.15, 506.59 346.96 C 501.79 349.76, 499.00 351.20, 494.03 353.35 C 489.06 355.50, 486.08 356.35, 481.74 357.69 C 477.39 359.03, 475.21 358.93, 472.30 360.05 C 469.40 361.18, 468.06 361.78, 467.23 363.32 C 466.40 364.86, 466.67 366.69, 468.14 367.75"

# The real, live frontend — a custom domain (elara.uncoverroads.com) on
# top of the same Vercel project that auto-deploys prototype/index.html on
# every push to main. Confirmed resolving and serving current code, not
# just configured. Set ELARA_APP_URL to override if this ever changes again.
APP_URL = os.environ.get("ELARA_APP_URL", "https://elara.uncoverroads.com")
# Reuses the same address the in-app "Feedback" link already sends to
# (a real, working inbox) rather than inventing a placeholder address at
# a domain ("elara.app") that isn't actually live yet — set
# ELARA_PUBLISHER_EMAIL to split this into its own dedicated inbox later.
PUBLISHER_EMAIL = os.environ.get("ELARA_PUBLISHER_EMAIL", "hello@uncoverroads.com")

_CATEGORY_LABEL = {
    "news": "News", "event": "Event", "business": "Business",
    "civic": "Civic", "crime": "Crime", "protest": "News", "traffic": "News",
}


def _wordmark_svg(width_px: int, color: str) -> str:
    return (
        f'<svg viewBox="{_WORDMARK_VIEWBOX}" '
        f'style="width:{width_px}px;height:auto;color:{color};display:inline-block;vertical-align:middle;">'
        f'<path d="{_WORDMARK_PATH_D}" fill="currentColor"/></svg>'
    )


def _pin_svg(width_px: int, color: str) -> str:
    return (
        f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" '
        f'style="width:{width_px}px;height:{width_px}px;color:{color};display:inline-block;vertical-align:middle;">'
        f'<path d="M12 2 C7 2 4 5.5 4 9.5 C4 15 12 22 12 22 C12 22 20 15 20 9.5 C20 5.5 17 2 12 2 Z"/>'
        f'<circle cx="12" cy="9.5" r="2.6"/></svg>'
    )


def _footer_html() -> str:
    # This page — not the in-app drawer — is where a publisher actually
    # lands (a shared link, a backlink check, a search of their own
    # headline), so this is the one place a removal-request contact
    # matters. Kept small and matter-of-fact, not a banner.
    return (
        '<div class="footer">'
        'Elara surfaces local news with AI-generated summaries, always linked back to the original source.<br>'
        'Publisher? Questions about your content, or a removal request:<br>'
        f'<a href="mailto:{html.escape(PUBLISHER_EMAIL)}">{html.escape(PUBLISHER_EMAIL)}</a>'
        '</div>'
    )


def _page_shell(body: str, title: str = "Elara", og_description: str = "", image_url: str | None = None) -> str:
    og_tags = (
        f'<meta property="og:title" content="{title}">\n'
        f'<meta property="og:description" content="{og_description}">\n'
        f'<meta property="og:type" content="article">\n'
    )
    if image_url:
        og_tags += (
            f'<meta property="og:image" content="{html.escape(image_url)}">\n'
            f'<meta property="og:image:width" content="1200">\n'
            f'<meta property="og:image:height" content="630">\n'
            # X/Twitter has its own separate card tags — it doesn't reliably
            # fall back to og:* alone, so these are needed too, not redundant.
            f'<meta name="twitter:card" content="summary_large_image">\n'
            f'<meta name="twitter:title" content="{title}">\n'
            f'<meta name="twitter:description" content="{og_description}">\n'
            f'<meta name="twitter:image" content="{html.escape(image_url)}">'
        )
    return f'''<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
{og_tags}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&family=Fredoka:wght@600;700&display=swap" rel="stylesheet">
<style>
  :root {{
    --bg: #f5ebe0; --ink: #4a3222; --ink-strong: #7a4a2a; --ink-body: #8a6a4e;
    --aged: #c9b8a3; --pin-ink: #2b2b2b; --card: #fffdf8;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; min-height: 100%; background: var(--bg); font-family: 'IBM Plex Sans', sans-serif; color: var(--ink); }}
  body {{ max-width: 480px; margin: 0 auto; display: flex; flex-direction: column; min-height: 100vh; }}
  .top {{ padding: 22px 22px 0; display: flex; align-items: center; gap: 7px; }}
  .top .word {{ font-family: 'Fredoka', sans-serif; font-weight: 700; font-size: 15px; }}
  .tag {{
    margin: 24px 22px 0; align-self: flex-start;
    font-family: 'IBM Plex Mono', monospace; font-size: 10.5px; font-weight: 600;
    letter-spacing: 0.06em; text-transform: uppercase; color: #524d44;
  }}
  .title {{
    margin: 6px 22px 0; font-family: 'IBM Plex Sans', sans-serif; font-weight: 600;
    font-size: 22px; line-height: 1.32; color: #1c1c1c;
  }}
  .body-text {{
    margin: 12px 22px 0; font-family: 'IBM Plex Sans', sans-serif; font-size: 15px;
    line-height: 1.6; color: #3a352c;
  }}
  /* Same pill shape and padding as .hook below — one primary, one
     secondary, but a matched pair, not two different button families.
     Label and domain sit on one row (not stacked) so the height matches
     .hook's single line too. The domain still isn't set in Fredoka
     (that's what broke before on a long domain) — it's a small mono
     fragment with its own capped width and ellipsis, so a long domain
     truncates instead of stretching the button or wrapping. */
  .cta {{
    margin: 22px 22px 0; cursor: pointer; text-decoration: none;
    display: flex; align-items: center; justify-content: center; gap: 6px;
    background: var(--ink-strong); color: #fffdf8; border: none; border-radius: 999px;
    padding: 12px 18px; box-shadow: 0 6px 18px rgba(122,74,42,0.35);
  }}
  .cta-label {{ font-family: 'Fredoka', sans-serif; font-weight: 700; font-size: 15px; white-space: nowrap; }}
  .cta-domain {{
    max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    /* Explicit 400 — without it this defaulted to "normal," but only
       500/600 were ever loaded for this font, so the browser silently
       substituted the nearest weight it had (500, medium), rendering
       heavier than intended for a small caption. 400 is now actually
       loaded (see the font link above) so this gets a true regular. */
    font-family: 'IBM Plex Mono', monospace; font-weight: 400; font-size: 11px; color: rgba(255,253,248,0.72);
  }}
  /* Secondary button now (outline pill, same family as the app's own
     .invite-btn.copy treatment) instead of plain inline text — reads as a
     clear second action under the primary "Read on X" button, not just a
     line of text with an arrow appended. align-items:center (not
     baseline) because the wordmark SVG has no real text baseline to align
     to — that was the source of the previous misalignment. Sits directly
     under the primary CTA now (tight margin) so the two actions read as
     one adjacent pair — previously the publisher-contact footer sat
     between them, visually splitting what are really the page's only two
     buttons. */
  .hook {{
    margin: 12px 22px 0; cursor: pointer; text-decoration: none;
    display: flex; align-items: center; justify-content: center; gap: 7px;
    background: var(--card); border: 1.5px solid var(--pin-ink); border-radius: 999px;
    padding: 12px 18px;
    font-family: 'IBM Plex Sans', sans-serif; font-weight: 500; font-size: 13.5px;
    color: var(--ink-body);
  }}
  .hook::after {{ content: '→'; color: var(--ink-strong); font-weight: 600; }}
  .tagline {{
    padding: 18px 22px 0; text-align: center;
    font-size: 12px; color: var(--ink-body); line-height: 1.5;
  }}
  /* No longer margin-top:auto/pinned to the flex-bottom — on a longer
     headline+subtitle that pushed this below the fold, needing a scroll
     to ever see the publisher-contact line. Sits right after both CTAs
     instead (not between them — see .hook above), inside the same first
     screenful on any real device. */
  .footer {{
    margin: 18px 22px 0; padding: 14px 0 0; text-align: center;
    border-top: 1px solid rgba(43,43,43,0.12);
    font-size: 10.5px; line-height: 1.6; color: #a8987f;
  }}
  .footer a {{ color: #8a6a4e; text-decoration: underline; }}
</style>
</head>
<body>
{body}
</body>
</html>'''


def render_share_page(item: dict | None, image_url: str | None = None) -> str:
    if item is None:
        body = f'''
  <div class="top">{_pin_svg(17, "var(--pin-ink)")}<span class="word">Elara</span></div>
  <p class="title" style="margin-top:60px;">This story isn't around anymore</p>
  <p class="body-text">It may have aged out of the feed. There's always something new on the map though.</p>
  <a class="cta" href="{html.escape(APP_URL)}">Open Elara</a>
  {_footer_html()}
'''
        return _page_shell(body, title="Elara")

    headline = html.escape(item.get("headline") or "")
    subtitle = html.escape(item.get("subtitle") or "")
    source_url = item.get("source_url") or APP_URL
    domain = urlparse(source_url).netloc.replace("www.", "") or "the source"
    category = _CATEGORY_LABEL.get(item.get("category"), "News")
    neighborhood = (item.get("neighborhood") or "").replace("_", " ")
    tag = f"{category} · {neighborhood}" if neighborhood else category

    body = f'''
  <div class="top">{_pin_svg(17, "var(--pin-ink)")}<span class="word">Elara</span></div>
  <span class="tag">{html.escape(tag)}</span>
  <p class="title">{headline}</p>
  <p class="body-text">{subtitle}</p>
  <a class="cta" href="{html.escape(source_url)}" target="_blank" rel="noopener">
    <span class="cta-label">Read Full Story</span>
    <span class="cta-domain">on {html.escape(domain)}</span>
  </a>
  <a class="hook" href="{html.escape(APP_URL)}"><span>Psst — there's more on</span>{_wordmark_svg(56, "var(--ink-strong)")}</a>
  {_footer_html()}
  <p class="tagline">No login. No noise. Just what's actually happening near you, live on a map.</p>
'''

    return _page_shell(
        body,
        title=f"{headline} — Elara",
        og_description=subtitle,
        image_url=image_url,
    )
