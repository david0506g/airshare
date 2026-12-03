using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace AirShareTray
{
    internal sealed class CoreClient
    {
        private readonly HttpClient _http = new HttpClient { Timeout = TimeSpan.FromSeconds(2.5) };
        public string BaseUrl { get; set; } = "http://127.0.0.1:47824/";

        private Uri Url(string path) => new Uri(new Uri(BaseUrl), path);

        public async Task<JsonElement> GetStateAsync(CancellationToken cancellationToken = default)
        {
            using var response = await _http.GetAsync(Url("api/state"), cancellationToken);
            response.EnsureSuccessStatusCode();
            var body = await response.Content.ReadAsStringAsync();
            using var document = JsonDocument.Parse(body);
            return document.RootElement.Clone();
        }

        public async Task<JsonElement> PostJsonAsync(string path, object payload, CancellationToken cancellationToken = default)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, Url(path));
            request.Headers.Add("X-AirShare-Request", "1");
            request.Content = new StringContent(
                JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
            using var response = await _http.SendAsync(request, cancellationToken);
            var body = await response.Content.ReadAsStringAsync();
            if (!response.IsSuccessStatusCode)
            {
                throw new InvalidOperationException(ErrorMessage(body, (int)response.StatusCode));
            }
            if (string.IsNullOrWhiteSpace(body)) return default;
            using var document = JsonDocument.Parse(body);
            return document.RootElement.Clone();
        }

        public async Task<JsonElement> PostEmptyAsync(string path, CancellationToken cancellationToken = default)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, Url(path));
            request.Headers.Add("X-AirShare-Request", "1");
            using var response = await _http.SendAsync(request, cancellationToken);
            var body = await response.Content.ReadAsStringAsync();
            if (!response.IsSuccessStatusCode)
            {
                throw new InvalidOperationException(ErrorMessage(body, (int)response.StatusCode));
            }
            if (string.IsNullOrWhiteSpace(body)) return default;
            using var document = JsonDocument.Parse(body);
            return document.RootElement.Clone();
        }

        public async Task<byte[]> GetBytesAsync(string path, CancellationToken cancellationToken = default)
        {
            using var response = await _http.GetAsync(Url(path), cancellationToken);
            response.EnsureSuccessStatusCode();
            return await response.Content.ReadAsByteArrayAsync();
        }

        public Task UploadFileAsync(
            string transferId,
            int index,
            string filePath,
            IProgress<long> progress,
            CancellationToken cancellationToken)
        {
            return UploadToPathAsync($"api/outbox/{transferId}/files/{index}", filePath, progress, cancellationToken);
        }

        public async Task UploadToPathAsync(
            string path,
            string filePath,
            IProgress<long> progress,
            CancellationToken cancellationToken)
        {
            ServicePointManager.Expect100Continue = false;
            var request = (HttpWebRequest)WebRequest.Create(Url(path));
            request.Method = "PUT";
            request.ContentType = "application/octet-stream";
            request.Timeout = 120000;
            request.ReadWriteTimeout = 120000;
            request.Headers["X-AirShare-Request"] = "1";
            var info = new FileInfo(filePath);
            request.ContentLength = info.Length;

            using var source = new FileStream(filePath, FileMode.Open, FileAccess.Read, FileShare.Read, 128 * 1024, true);
            using (var target = await request.GetRequestStreamAsync())
            {
                var buffer = new byte[128 * 1024];
                long sent = 0;
                while (true)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    var read = await source.ReadAsync(buffer, 0, buffer.Length, cancellationToken);
                    if (read <= 0) break;
                    await target.WriteAsync(buffer, 0, read, cancellationToken);
                    sent += read;
                    progress.Report(sent);
                }
            }

            try
            {
                using var response = (HttpWebResponse)await request.GetResponseAsync();
                using var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8);
                await reader.ReadToEndAsync();
            }
            catch (WebException error)
            {
                var detail = error.Message;
                if (error.Response is HttpWebResponse response)
                {
                    using var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8);
                    detail = ErrorMessage(await reader.ReadToEndAsync(), (int)response.StatusCode);
                }
                throw new InvalidOperationException(detail);
            }
        }

        private static string ErrorMessage(string body, int status)
        {
            try
            {
                using var document = JsonDocument.Parse(body);
                if (document.RootElement.TryGetProperty("error", out var error))
                {
                    var message = error.GetString();
                    if (!string.IsNullOrWhiteSpace(message)) return message;
                }
            }
            catch { }
            return $"后台返回 HTTP {status}";
        }
    }
}
