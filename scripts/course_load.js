import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  vus: 20,
  duration: '60s',
  thresholds: {
    checks: ['rate==1'],
    http_req_failed: ['rate==0'],
    http_req_duration: ['p(95)<500'],
    http_reqs: ['rate>10'],
  },
};

export default function () {
  const response = http.get(__ENV.COURSE_URL + '/api/v1/uploads/target', {
    headers: { Cookie: __ENV.COURSE_COOKIE },
  });
  check(response, {
    'student receives exactly the requested file': (r) => {
      if (r.status !== 200) return false;
      const data = r.json('data');
      return data.id === 'target' && data.files.length === 1;
    },
  });
  sleep(0.08);
}
