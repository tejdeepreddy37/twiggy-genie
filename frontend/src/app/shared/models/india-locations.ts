export interface LocalityOption {
  label: string;
  lat: number;
  lng: number;
}

export interface IndiaCityEntry {
  name: string;
  state: string;
  tier: 'Metro' | 'Tier-2' | 'Tier-3';
  catalogSupported: boolean;
  localities: LocalityOption[];
}

export const INDIA_CITIES: readonly IndiaCityEntry[] = [
  // Metro & Catalog-Backed Cities
  {
    name: 'Bengaluru',
    state: 'Karnataka',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Indiranagar', lat: 12.9784, lng: 77.6408 },
      { label: 'Koramangala', lat: 12.9352, lng: 77.6245 },
      { label: 'BTM Layout', lat: 12.9166, lng: 77.6101 },
      { label: 'HSR Layout', lat: 12.9116, lng: 77.6474 },
      { label: 'MG Road', lat: 12.9716, lng: 77.5946 },
      { label: 'Whitefield', lat: 12.9698, lng: 77.75 },
      { label: 'Jayanagar', lat: 12.9299, lng: 77.5838 },
      { label: 'Electronic City', lat: 12.8452, lng: 77.6602 },
    ],
  },
  {
    name: 'Hyderabad',
    state: 'Telangana',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Jubilee Hills', lat: 17.4319, lng: 78.4071 },
      { label: 'Banjara Hills', lat: 17.4156, lng: 78.4347 },
      { label: 'Madhapur', lat: 17.4483, lng: 78.3915 },
      { label: 'Gachibowli', lat: 17.4401, lng: 78.3489 },
      { label: 'Kondapur', lat: 17.4622, lng: 78.3568 },
      { label: 'Begumpet', lat: 17.4447, lng: 78.4664 },
      { label: 'Kukatpally', lat: 17.4948, lng: 78.3996 },
      { label: 'Secunderabad', lat: 17.4399, lng: 78.4983 },
    ],
  },
  {
    name: 'Chennai',
    state: 'Tamil Nadu',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Anna Salai', lat: 13.0604, lng: 80.2496 },
      { label: 'T. Nagar', lat: 13.0418, lng: 80.2341 },
      { label: 'Adyar', lat: 13.0012, lng: 80.2565 },
      { label: 'Velachery', lat: 12.9815, lng: 80.218 },
      { label: 'Anna Nagar', lat: 13.085, lng: 80.2101 },
      { label: 'OMR Thoraipakkam', lat: 12.9389, lng: 80.2356 },
    ],
  },
  {
    name: 'Mumbai',
    state: 'Maharashtra',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Bandra West', lat: 19.0596, lng: 72.8295 },
      { label: 'Marine Drive', lat: 18.9432, lng: 72.8235 },
      { label: 'Powai', lat: 19.1176, lng: 72.906 },
      { label: 'Andheri West', lat: 19.1136, lng: 72.8697 },
      { label: 'Lower Parel', lat: 18.9953, lng: 72.8295 },
      { label: 'Colaba', lat: 18.9067, lng: 72.8147 },
    ],
  },
  {
    name: 'Delhi',
    state: 'Delhi NCR',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Connaught Place', lat: 28.6315, lng: 77.2167 },
      { label: 'Hauz Khas', lat: 28.5494, lng: 77.2001 },
      { label: 'Saket', lat: 28.5245, lng: 77.2066 },
      { label: 'Rajouri Garden', lat: 28.6415, lng: 77.1209 },
      { label: 'Dwarka', lat: 28.5921, lng: 77.046 },
      { label: 'Karol Bagh', lat: 28.6519, lng: 77.1909 },
    ],
  },
  {
    name: 'Pune',
    state: 'Maharashtra',
    tier: 'Metro',
    catalogSupported: true,
    localities: [
      { label: 'Koregaon Park', lat: 18.5362, lng: 73.894 },
      { label: 'Baner', lat: 18.559, lng: 73.7868 },
      { label: 'Kothrud', lat: 18.5074, lng: 73.8077 },
      { label: 'Viman Nagar', lat: 18.5679, lng: 73.9143 },
      { label: 'Hinjewadi', lat: 18.5913, lng: 73.7389 },
    ],
  },

  // Pan-India Metro / Tier-2 / Tier-3 Coverage
  {
    name: 'Kolkata',
    state: 'West Bengal',
    tier: 'Metro',
    catalogSupported: false,
    localities: [
      { label: 'Park Street', lat: 22.5519, lng: 88.3528 },
      { label: 'Salt Lake', lat: 22.5867, lng: 88.4173 },
      { label: 'Ballygunge', lat: 22.528, lng: 88.3659 },
    ],
  },
  {
    name: 'Ahmedabad',
    state: 'Gujarat',
    tier: 'Metro',
    catalogSupported: false,
    localities: [
      { label: 'Navrangpura', lat: 23.0365, lng: 72.5611 },
      { label: 'SG Highway', lat: 23.0588, lng: 72.5071 },
      { label: 'Satellite', lat: 23.0276, lng: 72.5067 },
    ],
  },
  {
    name: 'Jaipur',
    state: 'Rajasthan',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'C-Scheme', lat: 26.9048, lng: 75.7997 },
      { label: 'Malviya Nagar', lat: 26.8549, lng: 75.8243 },
      { label: 'Vaishali Nagar', lat: 26.9124, lng: 75.7443 },
    ],
  },
  {
    name: 'Lucknow',
    state: 'Uttar Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Hazratganj', lat: 26.8467, lng: 80.9462 },
      { label: 'Gomti Nagar', lat: 26.8496, lng: 81.0072 },
      { label: 'Indira Nagar', lat: 26.8851, lng: 80.9963 },
    ],
  },
  {
    name: 'Kochi',
    state: 'Kerala',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Edappally', lat: 10.0261, lng: 76.3125 },
      { label: 'Kakkanad', lat: 10.0159, lng: 76.3419 },
      { label: 'Panampilly Nagar', lat: 9.9613, lng: 76.2994 },
    ],
  },
  {
    name: 'Chandigarh',
    state: 'Chandigarh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Sector 17', lat: 30.7398, lng: 76.7827 },
      { label: 'Sector 35', lat: 30.7228, lng: 76.7623 },
    ],
  },
  {
    name: 'Indore',
    state: 'Madhya Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Vijay Nagar', lat: 22.7533, lng: 75.8937 },
      { label: 'Palasia', lat: 22.7244, lng: 75.8839 },
    ],
  },
  {
    name: 'Coimbatore',
    state: 'Tamil Nadu',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'RS Puram', lat: 11.0086, lng: 76.9506 },
      { label: 'Peelamedu', lat: 11.0285, lng: 77.0028 },
    ],
  },
  {
    name: 'Visakhapatnam',
    state: 'Andhra Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'MVP Colony', lat: 17.741, lng: 83.3367 },
      { label: 'Dwaraka Nagar', lat: 17.7285, lng: 83.3065 },
      { label: 'Madhurawada', lat: 17.8209, lng: 83.3563 },
    ],
  },
  {
    name: 'Vijayawada',
    state: 'Andhra Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Benz Circle', lat: 16.4971, lng: 80.6531 },
      { label: 'MG Road', lat: 16.5062, lng: 80.648 },
      { label: 'Patamata', lat: 16.499, lng: 80.6656 },
    ],
  },
  {
    name: 'Warangal',
    state: 'Telangana',
    tier: 'Tier-3',
    catalogSupported: false,
    localities: [
      { label: 'Hanamkonda', lat: 18.0087, lng: 79.5582 },
      { label: 'Kazipet', lat: 17.9784, lng: 79.5123 },
    ],
  },
  {
    name: 'Tirupati',
    state: 'Andhra Pradesh',
    tier: 'Tier-3',
    catalogSupported: false,
    localities: [
      { label: 'Gandhi Road', lat: 13.6288, lng: 79.4192 },
      { label: 'Alipiri', lat: 13.6512, lng: 79.4063 },
    ],
  },
  {
    name: 'Guntur',
    state: 'Andhra Pradesh',
    tier: 'Tier-3',
    catalogSupported: false,
    localities: [
      { label: 'Brodipet', lat: 16.3067, lng: 80.4365 },
      { label: 'Arundelpet', lat: 16.3025, lng: 80.4426 },
    ],
  },
  {
    name: 'Mysuru',
    state: 'Karnataka',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Gokulam', lat: 12.3266, lng: 76.6258 },
      { label: 'Vijayanagar', lat: 12.3338, lng: 76.6128 },
    ],
  },
  {
    name: 'Mangaluru',
    state: 'Karnataka',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Kadri', lat: 12.8856, lng: 74.8559 },
      { label: 'Hampankatta', lat: 12.8698, lng: 74.843 },
    ],
  },
  {
    name: 'Nagpur',
    state: 'Maharashtra',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Dharampeth', lat: 21.1404, lng: 79.0596 },
      { label: 'Sitabuldi', lat: 21.1458, lng: 79.0882 },
    ],
  },
  {
    name: 'Surat',
    state: 'Gujarat',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Vesu', lat: 21.1418, lng: 72.7709 },
      { label: 'Adajan', lat: 21.1959, lng: 72.7933 },
    ],
  },
  {
    name: 'Bhopal',
    state: 'Madhya Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'MP Nagar', lat: 23.2313, lng: 77.4326 },
      { label: 'Arera Colony', lat: 23.2156, lng: 77.4304 },
    ],
  },
  {
    name: 'Patna',
    state: 'Bihar',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Boring Road', lat: 25.6127, lng: 85.1157 },
      { label: 'Kankarbagh', lat: 25.5941, lng: 85.1586 },
    ],
  },
  {
    name: 'Bhubaneswar',
    state: 'Odisha',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Patia', lat: 20.3533, lng: 85.8266 },
      { label: 'Saheed Nagar', lat: 20.2905, lng: 85.8453 },
    ],
  },
  {
    name: 'Guwahati',
    state: 'Assam',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'GS Road', lat: 26.1542, lng: 91.7717 },
      { label: 'Beltola', lat: 26.1277, lng: 91.8007 },
    ],
  },
  {
    name: 'Dehradun',
    state: 'Uttarakhand',
    tier: 'Tier-3',
    catalogSupported: false,
    localities: [
      { label: 'Rajpur Road', lat: 30.3556, lng: 78.0672 },
      { label: 'Clock Tower', lat: 30.3244, lng: 78.0418 },
    ],
  },
  {
    name: 'Thiruvananthapuram',
    state: 'Kerala',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Technopark', lat: 8.5569, lng: 76.8819 },
      { label: 'Pattom', lat: 8.5241, lng: 76.9366 },
    ],
  },
  {
    name: 'Madurai',
    state: 'Tamil Nadu',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'KK Nagar', lat: 9.9391, lng: 78.1497 },
      { label: 'Anna Nagar', lat: 9.9206, lng: 78.1419 },
    ],
  },
  {
    name: 'Noida',
    state: 'Uttar Pradesh',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Sector 18', lat: 28.5706, lng: 77.326 },
      { label: 'Sector 62', lat: 28.6279, lng: 77.3649 },
    ],
  },
  {
    name: 'Gurugram',
    state: 'Haryana',
    tier: 'Tier-2',
    catalogSupported: false,
    localities: [
      { label: 'Cyber City', lat: 28.4949, lng: 77.0895 },
      { label: 'MG Road', lat: 28.4795, lng: 77.0802 },
    ],
  },
];

export const INDIA_LOCALITIES_BY_CITY: Record<string, LocalityOption[]> = Object.fromEntries(
  INDIA_CITIES.map((c) => [c.name, c.localities]),
);

export function findCityEntry(name?: string | null): IndiaCityEntry | undefined {
  if (!name) return undefined;
  const lower = name.trim().toLowerCase();
  return INDIA_CITIES.find((c) => c.name.toLowerCase() === lower);
}
