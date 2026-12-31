# Other places on the campus

Besides buildings, an institution can add: sports complex, playground, swimming pool, gym, canteen, cafe, hostel, guest house, parking,
library, auditorium, open-air theatre, garden, square, health centre, shop, cash machine, bus stop, prayer room, and anything else with
a word of its own. The admin does it under **Find your way > Add another place**, in one form. Only name and kind are needed.

| What | How it works |
|---|---|
| Finding it | It is under Find your way for everybody, with its map links (Google Maps, Apple Maps, Waze, ...), "Where am I?" and the search. |
| Opening times | Times and days, also past midnight or day and night. The page says whether it is open now, in the time of the campus. |
| Courts, fields, halls, hostel rooms | Added at once by their number, and changed like rooms: name, seats, equipment, repairs, door sign. |
| Booking | Courts, fields, pools, gyms and stages are booked like a room, by whoever may book rooms. No class is ever put there by itself. |
| Hostel rooms | Nobody can book one, and air and power are never switched off there automatically. |
| Parking | A parking place with a number of places can be chosen on a visitor's pass, and the gate counts it. If the place is removed while visitors are on the way or inside, their passes still work at the gate, which then says to send them to another parking place. |
| Repairs | The whole place or a part of it can be closed and opened again, like a building. |
| The assistant | "Where is the canteen?", "Is the pool open?", "Where can I park?", "Which amenities do we have?", "Which courts are free now?" If you ask for a temple, a mosque or a church and there is none, it says so before it names the prayer room |
| Names and tags | Every building, place and bookable room can have tags of your own ("science", "open late"). They are in the forms, on the campus map and in 3D, and the search finds them. |
| The campus model | A house (hostel, canteen ...) is a building with floors; ground (playground, parking, garden ...) is flat. The model shows that it is there, not exactly where. |
| Plans | A hostel, a sports hall or a gym can be planned in Plan a building like every other room. A plan full of hostel rooms becomes a hostel. |

A place is a building with another `kind` (backend/amenities.py), so everything that works with buildings works with it. The outdoor
areas of earlier versions are still there; **Let people find it** makes one a place with times and a map position.
