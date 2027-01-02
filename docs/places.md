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
| The campus model | A house (hostel, canteen ...) is a building with floors; ground (playground, parking, garden ...) is flat. The model shows that it is there, and exactly where if it came from the map of the campus (below). |
| Plans | A hostel, a sports hall or a gym can be planned in Plan a building like every other room. A plan full of hostel rooms becomes a hostel. |

## From the map of the campus

Instead of adding everything by hand, the admin can send a picture of the campus map under **Find your way > From the map of your campus** (PNG, JPG, WebP, TIFF or BMP, at most 10 MB, at most 300 places).

1. Choose the picture. If you know how many metres the land on it is wide, say it. Otherwise the sports grounds on the map tell it, or the size of its houses, and the page says which.
2. **Look at the map first.** Nothing is stored yet. The map and the list of places lie side by side: correct names, kinds and floors, and take the tick away from what is wrong. What could not be read has no name; write it in.
3. Say where north is on the map. The compass on it tells you; OmniSpace does not read it.
4. **Add the places.** They stand in the 3D campus where the map shows them, with their outlines and the roads. A building that is in the campus already moves to its place.

How many floors a building has is not on a map, so that is always a guess. The picture is read on the server itself, by arithmetic and the same word reader as floor plans ([plans_from_drawings.md](plans_from_drawings.md)), and is not kept.
Maps drawn with coloured shapes work. A satellite picture or a floor plan does not, and the page says so.

A place is a building with another `kind` (backend/amenities.py), so everything that works with buildings works with it. The outdoor
areas of earlier versions are still there; **Let people find it** makes one a place with times and a map position.
