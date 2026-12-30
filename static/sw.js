self.addEventListener("install", () => {
    self.skipWaiting();
});

self.addEventListener("activate", (e) => {
    e.waitUntil(clients.claim());
});

self.addEventListener("fetch", (e) => {
    e.respondWith(fetch(e.request));
});

// Nhận thông báo đẩy từ Server ngay cả khi đã đóng App
self.addEventListener("push", (event) => {
    let data = { title: "Quản Lý Công Việc", body: "Bạn có thông báo mới", url: "/dashboard" };
    try {
        if (event.data) data = event.data.json();
    } catch (e) {}

    event.waitUntil(
        self.registration.showNotification(data.title || "Quản Lý Công Việc", {
            body: data.body || "",
            icon: "/static/icon.svg",
            badge: "/static/icon.svg",
            data: { url: data.url || "/dashboard" }
        })
    );
});

// Bấm vào thông báo thì mở thẳng trang công việc đó
self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const targetUrl = (event.notification.data && event.notification.data.url) || "/dashboard";
    event.waitUntil(
        clients.matchAll({ type: "window", includeUncontrolled: true }).then((winList) => {
            for (const client of winList) {
                if ("focus" in client) {
                    client.navigate(targetUrl);
                    return client.focus();
                }
            }
            if (clients.openWindow) return clients.openWindow(targetUrl);
        })
    );
});