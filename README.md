# 🎮 Linh Du Tiên Lữ 2 (Lyxl2) - Hệ Thống Tự Động Cập Nhật & Việt Hóa

Kho lưu trữ này chứa kịch bản tự động hóa (CI/CD) trên GitHub Actions:
- Tự động kiểm tra bản cập nhật mới trên máy chủ Tencent Cloud COS vào mỗi thứ 5 hàng tuần.
- Tự động tải bản gốc, nạp bộ từ điển Hán-Việt Tiên Hiệp tự nhiên, khử triệt để văn convert thô.
- Tích hợp bộ tự cập nhật (In-App Updater): Khi vào game, phát hiện bản mới sẽ hiển thị hộp thoại xác nhận tải và cài đặt trực tiếp.
- Ký số APK tự động bằng `uber-apk-signer`.
