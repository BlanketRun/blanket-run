// Areas to choose from when a phone does not share its position. Rough middle points of real
// areas in Delhi. Replace them with your own city. The map will make this list unnecessary.

export const PLACES = [
  { name: "Kashmere Gate", lat: 28.6675, lng: 77.2282 },
  { name: "Jama Masjid", lat: 28.6507, lng: 77.2334 },
  { name: "Connaught Place", lat: 28.6315, lng: 77.2167 },
  { name: "Karol Bagh", lat: 28.6519, lng: 77.1909 },
  { name: "Nizamuddin", lat: 28.589, lng: 77.251 },
  { name: "Sarai Kale Khan", lat: 28.5893, lng: 77.257 },
  { name: "Lajpat Nagar", lat: 28.5677, lng: 77.2433 },
  { name: "AIIMS", lat: 28.5672, lng: 77.21 },
  { name: "Dwarka Sector 10", lat: 28.581, lng: 77.059 },
];

/** Where this phone is. Rejects with words for people. */
export function whereAmI() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("This phone cannot share its position."));
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => resolve({ lat: round(coords.latitude), lng: round(coords.longitude) }),
      () => reject(new Error("We could not get your position. Choose an area instead.")),
      { timeout: 10_000, maximumAge: 60_000 },
    );
  });
}

const round = (degrees) => Math.round(degrees * 1e5) / 1e5;
