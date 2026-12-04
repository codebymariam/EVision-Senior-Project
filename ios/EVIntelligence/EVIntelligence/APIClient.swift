import Foundation

enum APIError: LocalizedError {
    case invalidURL
    case badResponse(Int, String?)
    case decoding(Error)
    case transport(Error)

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "Invalid backend URL. Open Settings and enter http://<Mac LAN IP>:8000."
        case .badResponse(let status, let detail):
            if let detail, !detail.isEmpty { return "Backend returned HTTP \(status): \(detail)" }
            return "Backend returned HTTP \(status)."
        case .decoding(let error):
            return "Could not read backend response: \(error.localizedDescription)"
        case .transport(let error):
            return "Backend connection failed: \(error.localizedDescription)"
        }
    }

    /// True when the request was cancelled because the screen that asked for it went away: not a failure to show.
    static func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if case .transport(let inner)? = error as? APIError { return isCancellation(inner) }
        return (error as? URLError)?.code == .cancelled
    }

    /// HTTP status when the server answered; nil for transport/decoding errors.
    var statusCode: Int? {
        if case .badResponse(let status, _) = self { return status }
        return nil
    }

    var serverDetail: String? {
        if case .badResponse(_, let detail) = self { return detail }
        return nil
    }
}

actor APIClient {
    static let shared = APIClient()
    private var authToken: String?
    private let session: URLSession = {
        let configuration = URLSessionConfiguration.default
        configuration.timeoutIntervalForRequest = 15
        configuration.waitsForConnectivity = false
        // Live, signed-in data: never answer a request from (or write it to) the device's HTTP cache. Without this,
        // URLCache replayed an earlier Decisions or recommendations response and the screen showed an old virtual time.
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: configuration)
    }()

    func setAuthToken(_ token: String?) {
        authToken = token
    }

    private func makeURL(baseURL: String, path: String, query: [URLQueryItem] = []) throws -> URL {
        let trimmed = baseURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard var components = URLComponents(string: trimmed + path), components.scheme != nil, components.host != nil else {
            throw APIError.invalidURL
        }
        if !query.isEmpty {
            components.queryItems = query
        }
        guard let url = components.url else {
            throw APIError.invalidURL
        }
        return url
    }

    private func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do {
            return try JSONDecoder().decode(type, from: data)
        } catch {
            throw APIError.decoding(error)
        }
    }

    private static func detail(from data: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return String(data: data, encoding: .utf8).map { String($0.prefix(300)) }
        }
        if let text = object["detail"] as? String { return text }
        if let list = object["detail"] as? [[String: Any]] {
            return list.compactMap { $0["msg"] as? String }.joined(separator: "; ")
        }
        return nil
    }

    private func perform(_ request: URLRequest) async throws -> Data {
        do {
            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse else {
                throw APIError.badResponse(-1, nil)
            }
            guard (200..<300).contains(http.statusCode) else {
                throw APIError.badResponse(http.statusCode, Self.detail(from: data))
            }
            return data
        } catch let error as APIError {
            throw error
        } catch {
            throw APIError.transport(error)
        }
    }

    private func authorized(_ url: URL, method: String = "GET") -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = method
        if let authToken, !authToken.isEmpty {
            request.setValue("Bearer \(authToken)", forHTTPHeaderField: "Authorization")
        }
        return request
    }

    func get<T: Decodable>(
        _ type: T.Type,
        baseURL: String,
        path: String,
        query: [URLQueryItem] = []
    ) async throws -> T {
        let url = try makeURL(baseURL: baseURL, path: path, query: query)
        let data = try await perform(authorized(url))
        return try decode(type, from: data)
    }

    /// `timeout` overrides the 15 s session default for slow reads (the forecast explanation computes on the backend).
    func getData(baseURL: String, path: String, query: [URLQueryItem] = [], timeout: TimeInterval? = nil) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path, query: query)
        var request = authorized(url)
        if let timeout { request.timeoutInterval = timeout }
        return try await perform(request)
    }

    /// POST returning the raw body (callers choose their own decoder).
    func postData<Request: Encodable>(baseURL: String, path: String, body: Request) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path)
        var request = authorized(url, method: "POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        return try await perform(request)
    }

    /// POST of a JSON body the caller has already encoded (with a plain JSONEncoder, as postData does), returning the raw
    /// body. The main-actor stores' generic helpers use it so that no Encodable conformance of a generic type has to
    /// cross into this actor (Swift's isolated-conformance check). `timeout` nil keeps the 15 s session default.
    func postJSON(baseURL: String, path: String, json: Data, timeout: TimeInterval? = nil) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path)
        var request = authorized(url, method: "POST")
        if let timeout { request.timeoutInterval = timeout }
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = json
        return try await perform(request)
    }

    /// POST / PUT with optional query items, returning the raw body (v19.0 operator settings and outlook scenarios).
    func sendData<Request: Encodable>(baseURL: String, path: String, query: [URLQueryItem] = [], method: String,
                                      body: Request) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path, query: query)
        var request = authorized(url, method: method)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        return try await perform(request)
    }

    /// v20.1: long-running POST (the controlled security demonstration takes ~30 s on the backend).
    func postDataLong<Request: Encodable>(baseURL: String, path: String, query: [URLQueryItem] = [], body: Request, timeout: TimeInterval = 300) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path, query: query)
        var request = authorized(url, method: "POST")
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        return try await perform(request)
    }

    /// DELETE with optional query items.
    func deleteData(baseURL: String, path: String, query: [URLQueryItem] = []) async throws -> Data {
        let url = try makeURL(baseURL: baseURL, path: path, query: query)
        return try await perform(authorized(url, method: "DELETE"))
    }

    func post<Request: Encodable, Response: Decodable>(
        _ responseType: Response.Type,
        baseURL: String,
        path: String,
        body: Request
    ) async throws -> Response {
        let url = try makeURL(baseURL: baseURL, path: path)
        var request = authorized(url, method: "POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        let data = try await perform(request)
        return try decode(responseType, from: data)
    }
}
