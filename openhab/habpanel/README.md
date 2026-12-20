# HABPanel

Панель `greenhouse` із чотирма екранами для різних операторів: «Клімат» (агроном), «Ґрунт і полив» (полив), «Керування» (оператор виконавчих пристроїв, перемикачі, повзунки PWM, уставка нагріву), «Аварії та діагностика» (стан вузла, RSSI, струм). Мобільна версія: плитки HABPanel перебудовуються за шириною екрана (gridster), меню в одну колонку.

Імпорт у працюючий openHAB (потрібен API-токен адміністратора):

```
curl -X POST -H "Content-Type: application/json" -H "Authorization: Bearer <TOKEN>" \
  --data @greenhouse_panelconfig.json http://localhost:8080/rest/ui/components/habpanel:panelconfig
```

Потрібен UI-пакет `habpanel` (`ui = basic,habpanel` в `services/addons.cfg`). Відомі недоліки: плитка-графік не перевірялась; уставка нагріву показує 0 °C, поки `Greenhouse_HeaterSet` порожній.
