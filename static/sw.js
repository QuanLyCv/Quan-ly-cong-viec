self.addEventListener("install", () => {
    self.skipWaiting();
});

self.addEventListener("activate", (e) => {
    e.waitUntil(clients.claim());
});

self.addEventListener("fetch", (e) => {
    e.respondWith(fetch(e.request));
});

self.addEventListener("push", (event) => {
    let data = { title: "Quản Lý Công Việc", body: "Bạn có công việc mới", url: "/dashboard", badge: 1 };
    try {
        if (event.data) data = event.data.json();
    } catch (e) {}

    const tasks = [
        self.registration.showNotification(data.title || "Quản Lý Công Việc", {
            body: data.body || "",
            icon: "/static/icon.svg",
            badge: "/static/icon.svg",
            data: { url: data.url || "/dashboard" }
        })
    ];

    // Hiện số màu đỏ ngoài biểu tượng App (hỗ trợ chuẩn trên iPhone PWA & trình duyệt hỗ trợ Badging)
    if (self.navigator && self.navigator.setAppBadge) {
        tasks.push(self.navigator.setAppBadge(Number(data.badge || 1)).catch(() => {}));
    }

    event.waitUntil(Promise.all(tasks));
});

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